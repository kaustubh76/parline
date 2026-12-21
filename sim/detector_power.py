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
    success 75% → 50%     reliability drop        57.5%
    +50% per run          large cost rise         70.5%
The final config (30, then every 10) is expected to fire less often on every row.
Publish what it actually measures; do not tune thresholds to the demo data.

Output: a markdown table, pasted into README and ADR-0005 unchanged.
Seeded per scenario (CRC32 of the scenario name) so the table is reproducible.
Writes nothing to out/.
"""

from __future__ import annotations

from collections.abc import Sequence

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


def simulate(name: str, trials: int, runs: int) -> float:
    """Fraction of trials in which the watch fires for this scenario."""
    raise NotImplementedError("detector_power.simulate: Appendix B")


def main(argv: Sequence[str] | None = None) -> int:
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
