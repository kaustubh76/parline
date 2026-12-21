"""Spend Regression: did this release make each success more expensive? (spec 6.9)

Metric: spend per success = Σ cost_actual (or mid) / number of successful runs,
per (agent, task, release). A failed run adds cost and no success, so a
reliability drop shows up as a spend rise. That is deliberate: it is what
the team pays.

Test: bootstrap the ratio (after / baseline − 1), resampling runs within each
release. Fire when the lower bound of the (1 − alpha) interval > min_rise.
Baseline = the most recent EARLIER release (first-seen order) with ≥ confirm_runs
runs for this key. State per key per release: last ``window`` runs as
(actual cost, ok, components).
Looks happen at confirm_runs, then every check_every runs. Each key fires at most
once per release (persisted), so the issue is not re-sent on every run.

Driver: the component (failure, waste, detour, bloat, provider) whose mean per
run rose most. ``driver_delta`` = that rise in USD per run.

Detector power (sim/detector_power.py) must be reported with the threshold
choice in ADR-0005. Do not tune thresholds on the demo data.
"""

from __future__ import annotations

from ..config import RegressionConfig
from ..types import Regression, RunRecord


def spend_per_success(costs: list[float], successes: list[bool]) -> float | None:
    """None if no successes (infinite spend per success).
    The caller treats None after a finite baseline as a fire."""
    raise NotImplementedError


def bootstrap_change(base: list[tuple[float, bool]], cur: list[tuple[float, bool]],
                     b: int, alpha: float, seed_key: str) -> tuple[float, float, float]:
    """(point, lo, hi) of after/before − 1. Resamples with zero successes count as +inf."""
    raise NotImplementedError("regression.bootstrap_change")


class RegressionWatch:
    def __init__(self, config: RegressionConfig) -> None:
        raise NotImplementedError

    def observe(self, rec: RunRecord) -> Regression | None:
        """Add a run; on a look, test against baseline; return a Regression once per
        (agent, task, release) when it fires, else None. Thread-safe; persists state."""
        raise NotImplementedError("RegressionWatch.observe: spec 6.9")
