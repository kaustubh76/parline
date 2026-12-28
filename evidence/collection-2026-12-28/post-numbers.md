# Post numbers: `evidence/collection-2026-12-28`

Generated 2026-12-28T07:24:47+00:00 by `tools/post_numbers.py`. Fill docs/post/draft.md from this file, then search it for "⟦" until none is left.

## Guards

| | Check | Detail |
|---|---|---|
| PASS | environment | all 24 runs are challenge |
| PASS | runs per release | v1 8, v2 8, v3 8 |
| PASS | prices | every priced run uses the snapshot of 2026-12-20T11:06:43Z |
| PASS | infrastructure | no run hit a GitHub rate limit or timeout |
| PASS | statement.txt | v1 → v3 matches the run log |
| PASS | sentry_check | 32/32 checks pass (evidence/sentry-check-challenge-2026-12-28.json) |

## Story

Recommended title: **B**, "My agent's fix made every answer cost +71% more. Sentry showed me where the money went."

| Title | Supported | Why |
|---|---|---|
| A | no | 0 of 8 v2 runs took the README shortcut (get_readme:ok, then an answer with no release evidence); v1 → v2 spend per success: +66%  (90%: +26% to +122%, significant) |
| B | yes | 5 of 8 v1 release questions went straight to get_latest_release and it worked; detour per priced run: v1 −$0.0000041, v3 $0.0000096; v1 → v3 spend per success: +71%  (90%: +33% to +122%, significant) |
| C | yes | neutral: fits any outcome |

Spec 15.3 fallbacks that apply:

- No README shortcut in v2: the regression section becomes "no regression, and here is the interval that says so"; do not claim one.
- No Spend Regression issue fired: say so and show the statement interval instead.

## Placeholders

| Placeholder | v1 | v2 | v3 | Source |
|---|---|---|---|---|
| ⟦statement.txt: runs per release⟧ | 8 | 8 | 8 | runs.jsonl; statement.txt "runs" |
| ⟦statement: success⟧ | 8 (100%) | 8 (100%) | 8 (100%) | statement.txt "success" (path not broken) |
| ⟦statement: spend/success⟧ | $0.000055 | $0.000092 | $0.000095 | statement.txt "spend/success" |
| ⟦statement: over par⟧ | $0.000055 | $0.00022 | $0.00015 | statement.txt "over par (excess)" |
| ⟦statement: median ratio⟧ | 0.88x (n=7) | 1.34x (n=8) | 1.06x (n=8) | statement.txt "median ratio to par" |
| ⟦statement: shortfall per priced run⟧ (biggest part) | none | detour $0.000016/run | detour $0.0000096/run | statement.txt "shortfall per priced run" |
| ⟦statement.txt: waste per priced run, per release⟧ | $0.0000 | $0.0000 | $0.0000 | statement.txt "shortfall per priced run", waste column |
| hidden tool failures | 1 | 0 | 0 | runs.jsonl extra.hidden_tool_failures |

| Placeholder | Value | Source |
|---|---|---|
| title ⟦pick after the collection⟧ | B: "My agent's fix made every answer cost +71% more. Sentry showed me where the money went." | Story section below |
| title B ⟦x%⟧ | +71% | statement.txt: v1 → v3 spend/success change |
| ⟦statement.txt: the v1 → v3 diff in spend per success …⟧ | $0.000055 → $0.000095 per success, +71%  (90%: +33% to +122%, significant) | statement.txt "spend/success" row |
| ⟦If a Spend Regression issue fired …⟧ | did not fire | regressions.json "fired"; sentry_check issues |
| ⟦runs⟧ (all releases) | 24 | runs.jsonl |
| ⟦runs.jsonl: hidden_tool_failures total⟧ | 1 | runs.jsonl extra.hidden_tool_failures |
| ⟦re-verify on the collection: … cost table⟧ | v1: no billed spans: Sentry's cost is its own estimate; v2: no billed spans: Sentry's cost is its own estimate; v3: no billed spans: Sentry's cost is its own estimate | evidence/sentry-check-challenge-2026-12-28.json: cost_observation |
| ⟦src/parline/data/snapshot.json: asof⟧ | 2026-12-20T11:06:43Z | src/parline/data/snapshot.json |

By hand:

- ⟦screenshot 1⟧ … ⟦screenshot 8⟧: docs/post/screenshots.md says where and what
- ⟦link; must play when logged out⟧: the video link
- ⟦one paragraph: the real failure …⟧: write it from the leads below
- ⟦team handles, if any⟧: team handles
- ⟦make test: the count it prints⟧: run make test on the published commit

## Leads for "What went wrong"

No broken run in the log.

Issues in the Sentry window:

- PARLINE-3: 2 events, [repo-scout/release_lookup] 2.2x par: $0.000089 over par, mostly extra turns beyond par
