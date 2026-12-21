"""Atomic JSON persistence for par, regression and price-cache state.

Why atomic: the hook may be killed mid-write (Ctrl-C during a data
collection). A torn par.json would silently reset the benchmark. Write to a
temporary file in the same directory, flush, fsync, then ``os.replace``.
"""

from __future__ import annotations

from typing import Any


def load_json(path: str | None, default: Any) -> Any:
    """Return the parsed file, or ``default`` if ``path`` is None, missing, or empty.

    A file that exists but does not parse is an error worth surfacing: rename it
    to ``<path>.corrupt-<unix time>`` and return ``default`` (never crash the host app).
    """
    raise NotImplementedError("store.load_json: spec 4.5")


def save_json(path: str | None, data: Any) -> None:
    """Atomically write ``data`` as JSON. No-op when ``path`` is None.

    Create parent directories. Temporary file in the same directory (so the
    rename is atomic on the same filesystem). ``os.replace`` at the end.
    """
    raise NotImplementedError("store.save_json: spec 4.5")


def append_jsonl(path: str | None, row: dict) -> None:
    """Append one JSON line. No-op when ``path`` is None. Create parent dirs."""
    raise NotImplementedError("store.append_jsonl: spec 5.6")
