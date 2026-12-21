# ADR-0005: Spend Regression thresholds and looks

Status: accepted (measured 2026-12-21 with `make sim`) · Date: 2026-12-21

## Context
Sentry's Endpoint Regression and Function Regression issues compare a metric
before and after a change and fire on a relative rise. Agents need the same for
spend, but the right metric is spend **per success**: a release that halves cost
per run while doubling failures is a regression.

Repeated looks at accumulating data inflate false alarms.

## Decision
- Metric: Σ cost ÷ successful runs, per `agent/task/release`.
- Test: percentile bootstrap (B = 600) of after/before − 1; fire when the 90%
  interval's lower bound exceeds +15% (same relative threshold as Sentry's
  endpoint detector).
- Looks: first at 30 runs of the new release, then every 10. Baseline: the most
  recent earlier release with ≥ 30 runs. At most one issue per key per release.
- Driver: the ledger component whose mean per run rose most.

## Evidence
Prototype configuration (first look 8, then every 4; 40 runs/release; 200 trials):
false alarms 3.0%; +30% per success fired 39.5%; success 75% → 50% fired 57.5%;
+50% per run fired 70.5%.

Final configuration, measured with `python sim/detector_power.py --trials 200 --runs 40`
against the shipped `RegressionWatch` (pasted unchanged):

| Scenario | True change | Fired: final config (first look 30, then every 10) | Fired: prototype config (first look 8, then every 4) |
|---|---|---|---|
| none | +0% per success | 1.0% | 2.0% |
| +10% per run | +10% per success | 4.0% | 10.0% |
| +30% per success | +30% per success | 29.0% | 38.5% |
| success 75% -> 50% | +50% per success | 46.5% | 60.0% |
| +50% per run | +50% per success | 64.0% | 73.5% |

Spend Regression detector, 200 trials per scenario, 40 runs per release, cost lognormal σ=0.35, baseline success 75%, fire when the 90% lower bound > +15% (B=600).

The prototype column re-runs the prototype's looks on this implementation and lands
within sampling noise of the prototype's own numbers above, which checks the
implementation independently. The final configuration fires less on every row, as
expected: a 1.0% false-alarm rate, at the cost of weaker detection for changes under
+50% at 40 runs per release. CI re-runs a 40-trial version and fails if false alarms
exceed 5%. Do not tune any threshold on the demo agent's data.

## Consequences
+ Low false-alarm rate; issues are rare and trusted.
− Weak detection for changes under +50% at 40 runs per release. Stated plainly
  in the README and the post; more runs per release is the remedy.
