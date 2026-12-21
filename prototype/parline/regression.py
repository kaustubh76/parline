"""Spend Regression: Sentry's Endpoint Regression issue, for what agents cost.

Sentry already opens an issue when an endpoint's p95 latency rises and stays
up. Agent runs are not endpoints, and cost is not latency, so nothing watches
the number that matters for an agent: **spend per successful run** of a task.

For every (agent, task), Parline keeps the runs of each release. Once the
current release and the release before it both have enough runs, it compares
spend per successful run with a bootstrap 90% interval. If the whole interval
sits above ``min_rise`` (default +15%, the same relative threshold Sentry's
endpoint detector uses), it opens one issue for that release, naming the
shortfall cause whose per-run share grew the most.

Spend per *successful* run is the right unit: a release that makes runs
cheaper but fails more often is a regression, and this catches it.
"""

from __future__ import annotations

import json
import os
import random
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional

from .ledger import COMPONENTS


@dataclass
class Regression:
    agent: str
    task: str
    release: str
    baseline: str
    change: float          # relative change in spend per successful run
    lo: float
    hi: float
    per_success_before: float
    per_success_after: float
    success_before: float
    success_after: float
    driver: str            # shortfall cause with the largest per-run increase
    driver_delta: float    # USD per run
    n_before: int
    n_after: int


def _per_success(runs: List[Dict]) -> Optional[float]:
    ok = sum(1 for r in runs if r["ok"])
    return sum(r["cost"] for r in runs) / ok if ok else None


def _boot(a: List[Dict], b: List[Dict], n: int, seed: int):
    pa, pb = _per_success(a), _per_success(b)
    if not pa or pb is None:
        return None
    rng = random.Random(seed)
    reps = []
    for _ in range(n):
        ra = _per_success([rng.choice(a) for _ in a])
        rb = _per_success([rng.choice(b) for _ in b])
        if ra and rb is not None:
            reps.append(rb / ra - 1)
    if len(reps) < n // 2:
        return None
    reps.sort()
    return pb / pa - 1, reps[int(.05 * len(reps))], reps[int(.95 * len(reps)) - 1]


class RegressionWatch:
    def __init__(self, path: Optional[str] = None, min_runs: int = 8, min_rise: float = 0.15,
                 check_every: int = 4, window: int = 200, bootstrap: int = 600) -> None:
        self.path = path
        self.min_runs = min_runs
        self.min_rise = min_rise
        self.check_every = check_every
        self.window = window
        self.bootstrap = bootstrap
        self._lock = threading.Lock()
        # "agent/task" -> {"order": [releases in first-seen order], "runs": {release: [...]}}
        self.state: Dict[str, Dict] = {}
        self.reported: Dict[str, bool] = {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
            self.state, self.reported = d.get("state", {}), d.get("reported", {})

    def _save(self) -> None:
        if self.path:
            with open(self.path, "w", encoding="utf-8") as fh:
                json.dump({"state": self.state, "reported": self.reported}, fh)

    def observe(self, agent: str, task: str, release: Optional[str], cost: float, ok: bool,
                components: Dict[str, float]) -> Optional[Regression]:
        """Record one priced run; return a Regression the first time one is confirmed."""
        if not release:
            return None
        key = f"{agent}/{task}"
        with self._lock:
            st = self.state.setdefault(key, {"order": [], "runs": {}})
            if release not in st["runs"]:
                st["order"].append(release)
                st["runs"][release] = []
            runs = st["runs"][release]
            runs.append({"cost": cost, "ok": ok,
                         "c": {c: float(components.get(c, 0.0)) for c in COMPONENTS}})
            del runs[:-self.window]
            self._save()
            idx = st["order"].index(release)
            if idx == 0 or len(runs) < self.min_runs or len(runs) % self.check_every:
                return None
            rkey = f"{key}@{release}"
            if self.reported.get(rkey):
                return None
            # baseline: the latest earlier release with enough runs
            base = next((r for r in reversed(st["order"][:idx])
                         if len(st["runs"][r]) >= self.min_runs), None)
            if base is None:
                return None
            before = list(st["runs"][base])
            after = list(runs)
        res = _boot(before, after, self.bootstrap, seed=len(after))
        if not res:
            return None
        change, lo, hi = res
        if lo <= self.min_rise:
            return None
        deltas = {c: (sum(r["c"][c] for r in after) / len(after))
                     - (sum(r["c"][c] for r in before) / len(before)) for c in COMPONENTS}
        driver = max(deltas, key=deltas.get)
        with self._lock:
            self.reported[rkey] = True
            self._save()
        return Regression(
            agent, task, release, base, change, lo, hi,
            _per_success(before), _per_success(after),
            sum(r["ok"] for r in before) / len(before), sum(r["ok"] for r in after) / len(after),
            driver, deltas[driver], len(before), len(after))
