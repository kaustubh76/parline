"""Atomic JSON persistence for par, regression and price-cache state.

Why atomic: the hook may be killed mid-write (Ctrl-C during a data
collection). A torn par.json would silently reset the benchmark. Write to a
temporary file in the same directory, flush, fsync, then ``os.replace``.

Failure policy:
* A missing or empty file is the normal "no state yet" case: return the default.
* A file that exists but does not parse is quarantined (renamed to
  ``<path>.corrupt-<unix time>``) so the evidence survives, a warning is logged,
  and the default is returned. The host application never crashes on bad state.
* Writes refuse NaN/Infinity (``allow_nan=False``): they are not JSON, and a
  file other tools cannot read is worse than a loud error the caller can log.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import threading
import time
from typing import Any

log = logging.getLogger("parline")

# One process-wide lock for appends: concurrent runs finishing on different
# threads must never interleave half-lines in the run log.
_APPEND_LOCK = threading.Lock()


def load_json(path: str | None, default: Any) -> Any:
    """Return the parsed file, or ``default`` if ``path`` is None, missing, or empty.

    A file that exists but does not parse is an error worth surfacing: rename it
    to ``<path>.corrupt-<unix time>`` and return ``default`` (never crash the host app).
    """
    if not path:
        return default
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        return default
    except OSError as exc:
        log.warning("parline: cannot read %s (%s); using defaults", path, exc)
        return default
    if not text.strip():
        return default
    try:
        return json.loads(text)
    except ValueError as exc:
        quarantine = f"{path}.corrupt-{int(time.time())}"
        try:
            os.replace(path, quarantine)
            log.warning("parline: %s is not valid JSON (%s); moved to %s", path, exc, quarantine)
        except OSError as move_exc:
            log.warning("parline: %s is not valid JSON (%s) and could not be moved (%s)",
                        path, exc, move_exc)
        return default


def save_json(path: str | None, data: Any) -> None:
    """Atomically write ``data`` as JSON. No-op when ``path`` is None.

    Create parent directories. Temporary file in the same directory (so the
    rename is atomic on the same filesystem). ``os.replace`` at the end.
    """
    if not path:
        return
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    fd, tmp = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    _fsync_dir(directory)


def append_jsonl(path: str | None, row: dict[str, Any]) -> None:
    """Append one JSON line. No-op when ``path`` is None. Create parent dirs."""
    if not path:
        return
    line = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    directory = os.path.dirname(os.path.abspath(path))
    with _APPEND_LOCK:
        os.makedirs(directory, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()


def _fsync_dir(directory: str) -> None:
    """Persist the rename itself (POSIX). Best effort: not every platform allows it."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
