# ADR-0002: Par is the median of the agent's own clean runs; the ledger is an exact identity

Status: accepted · Date: 2026-12-21

## Context
"This run cost $0.0052" is not actionable. "This run cost $0.0022 more than it
should have, and $0.0010 of that was a retry that bought nothing" is. That needs
a benchmark ("should") and an attribution of the difference.

Benchmark options: a user-typed budget (nobody knows the right number), the
mean of all runs (pulled up by the failures we want to expose), the minimum
(one lucky run becomes the bar), the median of clean runs.

## Decision
- Par = median market cost of the last 200 **clean** runs (healthy path, answered,
  fully priced) per `agent/task`, with a 90% bootstrap interval; provisional below 5.
- A run is judged against par **before** it is added, so it never grades itself.
- Pinned par overrides learning, for teams that do have a target.
- The ledger splits `actual − par` into failure, waste, detour, bloat, provider
  such that the parts sum **exactly** to the whole (spec 6.8). Detour may be
  negative (fewer turns than par); bloat absorbs the remainder by construction.
- Broken runs: the whole cost is `failure`. A failed run bought nothing,
  whatever par is.

## Consequences
+ Benchmark adapts to the agent and needs no configuration.
+ The identity makes the numbers checkable by a reader with a calculator.
− If most runs are unhealthy, par comes from few runs (provisional flag shows it).
− A systematic regression that keeps paths healthy moves par itself over 200 runs;
  that is what the Spend Regression detector (ADR-0005) is for.
− Waste is defined narrowly (a turn that only decided to retry the same tool).
  It undercounts; it never overcounts. Chosen on purpose.
