"""Par: what a clean run of a task should cost, learned from your own traces.

For every (agent, task) Parline keeps a rolling window of *clean* runs (the
agent answered, no failed path, no retry waste). Par is the median of their
market-marked cost, with a bootstrap confidence interval, the way a benchmark
rate is published with its error band. Medians make par robust: one runaway
run cannot drag the benchmark up and hide itself.

Until a task has ``min_runs`` clean runs, par is *provisional*: it is still
reported, but Parline will not raise over-par issues against it.
"""

from __future__ import annotations

import json
import os
import random
import statistics
import threading
import zlib
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Tuple


@dataclass
class Par:
    cost: float              # median marked cost of a clean run (USD)
    lo: float                # bootstrap CI low
    hi: float                # bootstrap CI high
    calls: float             # median model calls of a clean run
    duration_s: float        # median wall time of a clean run
    n: int                   # clean runs behind the estimate
    provisional: bool
    pinned: bool = False

    @property
    def per_call(self) -> float:
        return self.cost / self.calls if self.calls else self.cost


def bootstrap_ci(xs: List[float], stat=statistics.median, b: int = 400,
                 alpha: float = 0.10, seed: int = 7) -> Tuple[float, float]:
    if len(xs) < 2:
        x = xs[0] if xs else 0.0
        return x, x
    rng = random.Random(seed)
    reps = sorted(stat([rng.choice(xs) for _ in xs]) for _ in range(b))
    return reps[int(alpha / 2 * b)], reps[min(b - 1, int((1 - alpha / 2) * b))]


class ParBook:
    def __init__(self, path: Optional[str] = None, window: int = 200, min_runs: int = 5,
                 pinned: Optional[Dict[str, Dict[str, float]]] = None) -> None:
        """pinned: {"agent/task": {"cost": 0.002, "calls": 3, "duration_s": 4}}
        for teams that want a fixed budget instead of a learned one."""
        self.path = path
        self.window = window
        self.min_runs = min_runs
        self.pinned = pinned or {}
        self._lock = threading.Lock()
        self.runs: Dict[str, List[Dict[str, float]]] = {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                self.runs = json.load(fh).get("runs", {})

    @staticmethod
    def key(agent: str, task: str) -> str:
        return f"{agent}/{task}"

    def par(self, agent: str, task: str) -> Optional[Par]:
        k = self.key(agent, task)
        if k in self.pinned:
            p = self.pinned[k]
            c = float(p["cost"])
            return Par(c, c, c, float(p.get("calls", 1)), float(p.get("duration_s", 0)),
                       0, False, pinned=True)
        with self._lock:
            rs = list(self.runs.get(k, []))
        if not rs:
            return None
        costs = [r["cost"] for r in rs]
        lo, hi = bootstrap_ci(costs, seed=zlib.crc32(k.encode()))
        return Par(statistics.median(costs), lo, hi,
                   statistics.median(r["calls"] for r in rs),
                   statistics.median(r["duration_s"] for r in rs),
                   len(rs), len(rs) < self.min_runs)

    def add_clean(self, agent: str, task: str, cost: float, calls: int, duration_s: float) -> None:
        k = self.key(agent, task)
        with self._lock:
            lst = self.runs.setdefault(k, [])
            lst.append({"cost": cost, "calls": calls, "duration_s": duration_s})
            del lst[:-self.window]
            if self.path:
                with open(self.path, "w", encoding="utf-8") as fh:
                    json.dump({"runs": self.runs}, fh)

    def snapshot(self) -> Dict[str, Dict]:
        out = {}
        for k in list(self.runs):
            agent, task = k.split("/", 1)
            p = self.par(agent, task)
            if p:
                out[k] = asdict(p)
        return out
