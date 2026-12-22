"""Par: what a clean run of this agent on this task costs (spec 6.7).

Key ``agent/task``. Clean run = path verdict healthy AND terminal answer AND
priced coverage == 1. From the last ``window`` clean runs:
    par.cost = median(run mid cost) · par.calls = median(model calls)
    par.duration_s = median(wall time)
Interval: percentile bootstrap of the median, B = 400, 90% (5th/95th), seed CRC32(key).
Provisional while n < min_runs. Pinned pars (config) override learning.
Ordering rule: the hook calls ``get`` BEFORE ``record`` for a run, so a run is
never judged against a par that includes itself.

Why median of clean runs and not a target the user types: nobody knows what a
run "should" cost. The agent's own good days are the honest benchmark.
"""

from __future__ import annotations

import logging
import math
import random
import threading
import zlib
from collections import deque
from collections.abc import Mapping, Sequence
from typing import Any

from .. import store
from ..config import ParConfig
from ..pricing.mark import median
from ..types import Par

log = logging.getLogger("parline")
_STATE_VERSION = 1


def seed_for(key: str) -> int:
    """Stable across processes and Python versions (unlike the salted ``hash()``)."""
    return zlib.crc32(key.encode("utf-8"))


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolation percentile (numpy's default), ``q`` in [0, 1]."""
    if not sorted_values:
        raise ValueError("percentile of an empty sequence")
    pos = (len(sorted_values) - 1) * min(1.0, max(0.0, q))
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    a, b = sorted_values[lo], sorted_values[hi]
    if pos == lo or a == b:            # exact rank or equal ends (keeps ±inf from turning nan)
        return a
    if math.isinf(b):                  # interpolating towards +inf (a regression's "no successes")
        return b
    return a + (b - a) * (pos - lo)


def bootstrap_ci(values: Sequence[float], stat: str = "median", b: int = 400,
                 alpha: float = 0.10, seed_key: str = "") -> tuple[float, float]:
    """Percentile bootstrap of the median. Seed = zlib.crc32(seed_key) so the
    same data always gives the same interval (never Python's salted hash())."""
    if stat != "median":
        raise ValueError(f"unsupported statistic {stat!r}")
    data = list(values)
    if not data:
        raise ValueError("bootstrap of an empty sequence")
    if len(data) == 1:
        return data[0], data[0]
    rng = random.Random(seed_for(seed_key))
    n = len(data)
    stats = sorted(median([data[rng.randrange(n)] for _ in range(n)]) for _ in range(max(1, b)))
    return percentile(stats, alpha / 2), percentile(stats, 1 - alpha / 2)


def par_key(agent: str, task: str) -> str:
    return f"{agent}/{task}"


class ParBook:
    """Rolling clean-run history per (agent, task). Thread-safe; persisted on each update."""

    def __init__(self, config: ParConfig) -> None:
        self.config = config
        self._lock = threading.RLock()
        self._runs: dict[str, deque[tuple[float, float, float]]] = {}
        self._cache: dict[str, Par] = {}
        self._generation: dict[str, int] = {}   # bumped on every record: guards the cache
        self._pinned = {k: self._pinned_par(v) for k, v in config.pinned.items()}
        self._save_failed = False
        self._load()

    # ------------------------------------------------------------- state
    def _load(self) -> None:
        data = store.load_json(self.config.path, {})
        runs = data.get("runs") if isinstance(data, dict) else None
        if not isinstance(runs, dict):
            return
        for key, rows in runs.items():
            dq: deque[tuple[float, float, float]] = deque(maxlen=self.config.window)
            for row in rows if isinstance(rows, list) else []:
                parsed = _row(row)
                if parsed is not None:
                    dq.append(parsed)
            if dq:
                self._runs[str(key)] = dq

    def _save(self) -> None:
        store.save_json(self.config.path, {
            "version": _STATE_VERSION,
            "window": self.config.window,
            "runs": {k: [list(r) for r in dq] for k, dq in self._runs.items()},
        })

    def _persist(self) -> None:
        """Per-run save, best effort (caller holds the lock). A full or read-only disk must
        not cost the run its verdict: keep the state in memory, warn once, try again on the
        next run. ``flush`` (at exit) still raises, so the caller can report it."""
        try:
            self._save()
        except Exception as exc:
            if not self._save_failed:
                self._save_failed = True
                log.warning("parline: cannot save par state to %s (%s); keeping it in memory",
                            self.config.path, exc)
        else:
            self._save_failed = False

    @staticmethod
    def _pinned_par(spec: Mapping[str, float]) -> Par:
        cost = float(spec["cost"])
        calls = float(spec.get("calls", 1.0))
        duration = float(spec.get("duration_s", 0.0))
        return Par(cost=cost, lo=cost, hi=cost, calls=calls, duration_s=duration, n=0,
                   provisional=False, pinned=True)

    # ----------------------------------------------------------- public
    def get(self, agent: str, task: str) -> Par | None:
        """Pinned par if configured; else computed; None if no clean runs yet.
        Cache the computed Par until the next ``record`` for that key."""
        return self._get(par_key(agent, task))

    def _get(self, key: str) -> Par | None:
        if key in self._pinned:
            return self._pinned[key]
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                return cached
            rows = list(self._runs.get(key, ()))
            generation = self._generation.get(key, 0)
        if not rows:
            return None
        costs = [r[0] for r in rows]
        lo, hi = bootstrap_ci(costs, b=self.config.bootstrap, alpha=self.config.alpha, seed_key=key)
        par = Par(cost=median(costs), lo=lo, hi=hi, calls=median([r[1] for r in rows]),
                  duration_s=median([r[2] for r in rows]), n=len(rows),
                  provisional=len(rows) < self.config.min_runs)
        with self._lock:
            if self._generation.get(key, 0) == generation:   # no record raced in meanwhile
                self._cache[key] = par
        return par

    def record(self, agent: str, task: str, cost: float, calls: int, duration_s: float) -> None:
        """Add one clean run; trim to window; persist."""
        if not all(math.isfinite(x) for x in (cost, calls, duration_s)) or cost < 0:
            log.debug("parline: par ignored a non-finite or negative run for %s/%s", agent, task)
            return
        key = par_key(agent, task)
        with self._lock:
            dq = self._runs.setdefault(key, deque(maxlen=self.config.window))
            dq.append((float(cost), float(calls), float(duration_s)))
            self._generation[key] = self._generation.get(key, 0) + 1
            self._cache.pop(key, None)
            self._persist()

    def flush(self) -> None:
        with self._lock:
            self._save()

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """JSON-able state, for the statement CLI and tests."""
        with self._lock:
            keys = sorted(set(self._runs) | set(self._pinned))
        out: dict[str, dict[str, Any]] = {}
        for key in keys:
            par = self._get(key)
            if par is not None:
                out[key] = {"cost": par.cost, "lo": par.lo, "hi": par.hi, "calls": par.calls,
                            "duration_s": par.duration_s, "n": par.n,
                            "provisional": par.provisional, "pinned": par.pinned}
        return out


def _row(row: Any) -> tuple[float, float, float] | None:
    try:
        cost, calls, duration = (float(x) for x in row)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(x) for x in (cost, calls, duration)):
        return None
    return cost, calls, duration
