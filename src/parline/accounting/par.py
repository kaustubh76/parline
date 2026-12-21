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

from collections.abc import Sequence

from ..config import ParConfig
from ..types import Par


def bootstrap_ci(values: Sequence[float], stat: str = "median", b: int = 400,
                 alpha: float = 0.10, seed_key: str = "") -> tuple[float, float]:
    """Percentile bootstrap of the median. Seed = zlib.crc32(seed_key) so the
    same data always gives the same interval (never Python's salted hash())."""
    raise NotImplementedError("par.bootstrap_ci")


class ParBook:
    """Rolling clean-run history per (agent, task). Thread-safe; persisted on each update."""

    def __init__(self, config: ParConfig) -> None:
        raise NotImplementedError

    def get(self, agent: str, task: str) -> Par | None:
        """Pinned par if configured; else computed; None if no clean runs yet.
        Cache the computed Par until the next ``record`` for that key."""
        raise NotImplementedError("ParBook.get: spec 6.7")

    def record(self, agent: str, task: str, cost: float, calls: int, duration_s: float) -> None:
        """Add one clean run; trim to window; persist."""
        raise NotImplementedError("ParBook.record")

    def snapshot(self) -> dict[str, dict]:
        """JSON-able state, for the statement CLI and tests."""
        raise NotImplementedError
