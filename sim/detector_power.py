"""False-alarm rate and power of the Spend Regression detector (spec Appendix B).

    python sim/detector_power.py --trials 200 --runs 40

For each scenario, simulate a baseline release and a new release of ``--runs``
runs each, feed them through ``RegressionWatch`` with the configured looks, and
count the fraction of trials that fire. Scenarios (cost per run drawn from a
lognormal fitted to clean runs, sigma 0.35; success Bernoulli):

    scenario              change                  prototype config (8, then every 4)
    none                  nothing                 3.0%   ← must stay ≤ 5% with the final config
    +10% per run          below threshold         9.0%
    +30% per success      cost rise               39.5%
    success 75% -> 50%    reliability drop        57.5%
    +50% per run          large cost rise         70.5%
The final config (30, then every 10) is expected to fire less often on every row.
Publish what it actually measures; do not tune thresholds to the demo data.

Output: a markdown table, pasted into README and ADR-0005 unchanged.
Seeded per scenario (CRC32 of the scenario name) so the table is reproducible.
Writes nothing to out/.

The detector under test is the real one: runs go through ``RegressionWatch.observe``
exactly as the hook sends them (state in memory, ``path=None``). Each trial is an
independent watch. A failed run costs the same as a successful one (it spent the
same turns); that is what makes a reliability drop a spend-per-success rise.
"""

from __future__ import annotations

import argparse
import math
import random
import sys
import time
import zlib
from collections.abc import Sequence

from parline.config import RegressionConfig
from parline.detect.regression import RegressionWatch
from parline.types import RunRecord

SCENARIOS = {
    "none": {"cost_mult": 1.0, "success_after": 0.75},
    "+10% per run": {"cost_mult": 1.10, "success_after": 0.75},
    "+30% per success": {"cost_mult": 1.30, "success_after": 0.75},
    "success 75% -> 50%": {"cost_mult": 1.0, "success_after": 0.50},
    "+50% per run": {"cost_mult": 1.50, "success_after": 0.75},
}
BASE_SUCCESS = 0.75
BASE_COST = 0.0021
SIGMA = 0.35

FINAL = RegressionConfig(path=None)                                   # 30, then every 10
PROTOTYPE = RegressionConfig(path=None, confirm_runs=8, check_every=4)


def _record(release: str, cost: float, ok: bool, i: int) -> RunRecord:
    comps = {"failure": 0.0 if ok else cost, "waste": 0.0, "detour": 0.0, "bloat": 0.0,
             "provider": 0.0}
    return RunRecord(
        ts=float(i), duration_s=10.0, release=release, environment="sim", agent="sim",
        task="t", path_id="pp_sim", signature="=>answer",
        path_verdict="healthy" if ok else "broken", motifs=[], tool_calls=2,
        failed_tool_calls=0, sentry_tool_errors=0, tokens_total=3000, cost_mid=cost,
        cost_actual=cost, par=None, par_provisional=None, over_par=None, ratio=None,
        dominant="none", components=comps, coverage=1.0,
        verdict="on_par" if ok else "blind", top_span="", host=None, trace_id="0" * 32,
        span_id="0" * 16)


def _cost(rng: random.Random, mult: float) -> float:
    # mean-preserving lognormal: E[cost] = BASE_COST * mult
    return BASE_COST * mult * math.exp(rng.gauss(0.0, SIGMA) - SIGMA * SIGMA / 2)


def simulate(name: str, trials: int, runs: int, config: RegressionConfig = FINAL) -> float:
    """Fraction of trials in which the watch fires for this scenario."""
    scenario = SCENARIOS[name]
    rng = random.Random(zlib.crc32(name.encode()))
    fired = 0
    for _ in range(trials):
        watch = RegressionWatch(config)
        for i in range(runs):
            watch.observe(_record("base", _cost(rng, 1.0), rng.random() < BASE_SUCCESS, i))
        hit = False
        for i in range(runs):
            ok = rng.random() < scenario["success_after"]
            hit = watch.observe(_record("new", _cost(rng, scenario["cost_mult"]), ok, runs + i)) \
                is not None or hit
        fired += hit
    return fired / trials


def _true_change(name: str) -> str:
    s = SCENARIOS[name]
    per_success = s["cost_mult"] * BASE_SUCCESS / s["success_after"] - 1
    return f"{per_success * 100:+.0f}% per success"


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--trials", type=int, default=200)
    p.add_argument("--runs", type=int, default=40)
    args = p.parse_args(argv)
    if args.runs < FINAL.confirm_runs:
        print(f"--runs must be ≥ {FINAL.confirm_runs} (the final config's first look)",
              file=sys.stderr)
        return 1
    started = time.time()
    print(f"Spend Regression detector, {args.trials} trials per scenario, {args.runs} runs per "
          f"release, cost lognormal σ={SIGMA}, baseline success {BASE_SUCCESS:.0%}, "
          f"fire when the 90% lower bound > +{FINAL.min_rise:.0%} (B={FINAL.bootstrap}).\n")
    print(f"| Scenario | True change | Fired: final config (first look {FINAL.confirm_runs}, "
          f"then every {FINAL.check_every}) | Fired: prototype config (first look "
          f"{PROTOTYPE.confirm_runs}, then every {PROTOTYPE.check_every}) |")
    print("|---|---|---|---|")
    worst_false_alarm = 0.0
    for name in SCENARIOS:
        final = simulate(name, args.trials, args.runs, FINAL)
        proto = simulate(name, args.trials, args.runs, PROTOTYPE)
        if name == "none":
            worst_false_alarm = final
        print(f"| {name} | {_true_change(name)} | {final:.1%} | {proto:.1%} |")
    print(f"\nseeded per scenario (CRC32 of its name); {time.time() - started:.0f}s")
    if worst_false_alarm > 0.05:
        print(f"FALSE-ALARM RATE {worst_false_alarm:.1%} EXCEEDS 5%", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
