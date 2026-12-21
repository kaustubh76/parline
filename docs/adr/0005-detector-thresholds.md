# ADR-0005: Spend Regression thresholds and looks

Status: proposed (finalise after `make sim` with the final config) · Date: 2026-12-21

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

Final configuration: **fill in from `make sim` before submission.** Do not
tune any threshold on the demo agent's data.

## Consequences
+ Low false-alarm rate; issues are rare and trusted.
− Weak detection for changes under +50% at 40 runs per release. Stated plainly
  in the README and the post; more runs per release is the remedy.
