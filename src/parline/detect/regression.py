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

Success here means the path was not broken (the run delivered something),
matching the statement's definition. Runs without a release or without any
priced call carry no spend information and are ignored.
"""

from __future__ import annotations

import logging
import math
import random
import threading
from collections import deque
from collections.abc import Sequence
from typing import Any

from .. import conventions as C
from .. import store
from ..accounting.par import percentile, seed_for
from ..config import RegressionConfig
from ..types import Regression, RunRecord

log = logging.getLogger("parline")
_STATE_VERSION = 1
Run = tuple[float, bool, tuple[float, ...]]          # (cost, ok, components in COMPONENTS order)


def spend_per_success(costs: Sequence[float], successes: Sequence[bool]) -> float | None:
    """None if no successes (infinite spend per success).
    The caller treats None after a finite baseline as a fire."""
    ok = sum(1 for s in successes if s)
    return sum(costs) / ok if ok else None


def _change(base_cost: float, base_ok: int, cur_cost: float, cur_ok: int) -> float:
    """after/before − 1, with the infinite cases spelled out (no NaN can come out)."""
    if base_ok == 0 and cur_ok == 0:
        return 0.0
    if cur_ok == 0:
        return math.inf                               # nothing succeeded after: unbounded rise
    if base_ok == 0 or base_cost == 0:
        return -1.0 if base_ok == 0 else (math.inf if cur_cost > 0 else 0.0)
    return (cur_cost / cur_ok) / (base_cost / base_ok) - 1.0


def bootstrap_change(base: list[tuple[float, bool]], cur: list[tuple[float, bool]],
                     b: int, alpha: float, seed_key: str) -> tuple[float, float, float]:
    """(point, lo, hi) of after/before − 1. Resamples with zero successes count as +inf."""
    if not base or not cur:
        raise ValueError("both releases need runs")
    point = _change(sum(c for c, _ in base), sum(o for _, o in base),
                    sum(c for c, _ in cur), sum(o for _, o in cur))
    rng = random.Random(seed_for(seed_key))
    nb, nc = len(base), len(cur)
    stats = []
    for _ in range(max(1, b)):
        bs = rng.choices(base, k=nb)
        cs = rng.choices(cur, k=nc)
        stats.append(_change(sum(c for c, _ in bs), sum(o for _, o in bs),
                             sum(c for c, _ in cs), sum(o for _, o in cs)))
    stats.sort()
    return point, percentile(stats, alpha / 2), percentile(stats, 1 - alpha / 2)


class RegressionWatch:
    def __init__(self, config: RegressionConfig) -> None:
        self.config = config
        self._lock = threading.RLock()
        # key -> {"order": [release, ...], "runs": {release: deque[Run]},
        #         "seen": {release: int}, "fired": set[release]}
        self._keys: dict[str, dict[str, Any]] = {}
        self._save_failed = False
        self._load()

    # ------------------------------------------------------------- state
    def _entry(self, key: str) -> dict[str, Any]:
        entry = self._keys.get(key)
        if entry is None:
            entry = self._keys[key] = {"order": [], "runs": {}, "seen": {}, "fired": set()}
        return entry

    def _load(self) -> None:
        data = store.load_json(self.config.path, {})
        keys = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(keys, dict):
            return
        for key, raw in keys.items():
            if not isinstance(raw, dict):
                continue
            entry = self._entry(str(key))
            for release in raw.get("order") or []:
                rows = (raw.get("runs") or {}).get(release) or []
                runs: deque[Run] = deque(maxlen=self.config.window)
                for row in rows:
                    parsed = _parse_run(row)
                    if parsed is not None:
                        runs.append(parsed)
                entry["order"].append(release)
                entry["runs"][release] = runs
                entry["seen"][release] = int((raw.get("seen") or {}).get(release) or len(runs))
            entry["fired"] = set(raw.get("fired") or [])

    def _save(self) -> None:
        store.save_json(self.config.path, {"version": _STATE_VERSION, "keys": {
            key: {"order": e["order"],
                  "runs": {r: [[c, ok, list(comp)] for c, ok, comp in e["runs"][r]]
                           for r in e["order"]},
                  "seen": e["seen"], "fired": sorted(e["fired"])}
            for key, e in self._keys.items()}})

    def _persist(self) -> None:
        """Per-run save, best effort (caller holds the lock). A failed write must not lose
        the run or a regression already marked fired: keep the state in memory, warn once,
        try again on the next run. ``flush`` (at exit) still raises."""
        try:
            self._save()
        except Exception as exc:
            if not self._save_failed:
                self._save_failed = True
                log.warning("parline: cannot save regression state to %s (%s); keeping it in "
                            "memory", self.config.path, exc)
        else:
            self._save_failed = False

    def flush(self) -> None:
        with self._lock:
            self._save()

    # ---------------------------------------------------------- observe
    def observe(self, rec: RunRecord) -> Regression | None:
        """Add a run; on a look, test against baseline; return a Regression once per
        (agent, task, release) when it fires, else None. Thread-safe; persists state."""
        cost = rec.cost_actual if rec.cost_actual is not None else rec.cost_mid
        if not rec.release or cost is None or not math.isfinite(cost):
            return None
        run: Run = (float(cost), rec.path_verdict != "broken",
                    tuple(float(rec.components.get(c, 0.0) or 0.0) for c in C.COMPONENTS))
        key = f"{rec.agent}/{rec.task}"
        cfg = self.config
        with self._lock:
            entry = self._entry(key)
            if rec.release not in entry["runs"]:
                entry["order"].append(rec.release)
                entry["runs"][rec.release] = deque(maxlen=cfg.window)
                entry["seen"][rec.release] = 0
            entry["runs"][rec.release].append(run)
            entry["seen"][rec.release] += 1
            n = entry["seen"][rec.release]
            look = n == cfg.confirm_runs or (
                n > cfg.confirm_runs and (n - cfg.confirm_runs) % max(1, cfg.check_every) == 0)
            baseline = self._baseline(entry, rec.release) if look else None
            if not look or baseline is None or rec.release in entry["fired"]:
                self._persist()
                return None
            base = list(entry["runs"][baseline])
            cur = list(entry["runs"][rec.release])
        regression = self._test(rec, key, baseline, base, cur, n)
        with self._lock:
            if regression is not None:
                if rec.release in entry["fired"]:     # another thread fired first
                    regression = None
                else:
                    entry["fired"].add(rec.release)
            self._persist()
        return regression

    def _baseline(self, entry: dict[str, Any], release: str) -> str | None:
        earlier = entry["order"][:entry["order"].index(release)]
        for candidate in reversed(earlier):
            runs = entry["runs"][candidate]
            if len(runs) >= self.config.confirm_runs and any(ok for _, ok, _ in runs):
                return str(candidate)
        return None

    def _test(self, rec: RunRecord, key: str, baseline: str, base: list[Run], cur: list[Run],
              n: int) -> Regression | None:
        cfg = self.config
        point, lo, hi = bootstrap_change([(c, ok) for c, ok, _ in base],
                                         [(c, ok) for c, ok, _ in cur],
                                         cfg.bootstrap, cfg.alpha, f"{key}|{rec.release}|{n}")
        if not lo > cfg.min_rise:
            return None
        before = spend_per_success([c for c, _, _ in base], [ok for _, ok, _ in base])
        after = spend_per_success([c for c, _, _ in cur], [ok for _, ok, _ in cur])
        deltas = [(sum(r[2][i] for r in cur) / len(cur)) - (sum(r[2][i] for r in base) / len(base))
                  for i in range(len(C.COMPONENTS))]
        best = max(range(len(C.COMPONENTS)), key=lambda i: (deltas[i], -i))
        return Regression(
            agent=rec.agent, task=rec.task, release=str(rec.release), baseline=baseline,
            change=point, lo=lo, hi=hi,
            per_success_before=before if before is not None else math.inf,
            per_success_after=after if after is not None else math.inf,
            success_before=sum(ok for _, ok, _ in base) / len(base),
            success_after=sum(ok for _, ok, _ in cur) / len(cur),
            driver=C.COMPONENTS[best], driver_delta=deltas[best],
            n_before=len(base), n_after=len(cur),
        )


def _parse_run(row: Any) -> Run | None:
    try:
        cost, ok, comps = row
        parsed = (float(cost), bool(ok), tuple(float(x) for x in comps))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed[0]) or len(parsed[2]) != len(C.COMPONENTS):
        return None
    return parsed
