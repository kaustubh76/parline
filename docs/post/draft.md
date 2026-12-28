---
title: "My agent's fix made every answer cost +71% more. Sentry showed me where the money went."
published: false
tags: sentrychallenge, ai, python, observability
---

<!-- Filled from evidence/collection-2026-12-28/post-numbers.md (environment "challenge",
24 runs, prices of the 2026-12-20T11:06:43Z snapshot). Image slots are HTML comments: they
do not render on DEV, so the post reads cleanly with or without the screenshots. -->

## What I Built

**Repo Scout** is a small research agent that answers questions like "what is the latest
release of vLLM?" and "is there an open issue about a memory leak in Bun?". It calls an
open-weight model (`nvidia/nemotron-3.5-lightning`, on OpenRouter's free endpoint) and four
GitHub tools. I shipped it in three releases, each with a different prompt and tool behaviour,
and traced all of them with Sentry.

The free endpoint billed $0 for every call, and that is a trap for any cost tool: a $0 bill
says nothing about whether a release got better or worse. Parline judges each call at the
market price of the same model when you pay for it (OpenRouter's catalog price, from the
price snapshot of 2026-12-20T11:06:43Z), so the releases can still be compared. The free tier
also capped the collection at 50 model calls a day: 24 runs over two days, 8 per release, not
the 40 per release I had planned. Everything below is what those runs show, with the
intervals that size allows.

**Parline** answers the question Sentry's cost view leaves open: *what should this run have
cost, and where did the rest go?* It is a `before_send_span` hook for the Sentry Python SDK
3.x: no server, no database, no extra service. Setup is one line:

```python
sentry_sdk.init(dsn=..., traces_sample_rate=1.0, before_send_span=Parline())
```

Because SDK 3.x streams spans as they end, children first, the hook sees every model call
and tool call of a run before the run's own agent span leaves the process. So it can judge
the whole run and write the verdict onto that agent span, where Sentry's trace view,
Explore, dashboards and alerts can use it.

## How I Traced My Agent with Sentry

Each run is one trace. Spans are hand-written to Sentry's `gen_ai` conventions, so Sentry's
Agents views (cost, tokens, tools, Conversations) work as they would for any agent:

```
invoke_agent repo-scout          gen_ai.invoke_agent    one per run
├─ chat nemotron-3.5-lightning  gen_ai.chat            tokens, billed cost, serving host
├─ execute_tool search_repos     gen_ai.execute_tool    arguments, result, HTTP status
│  └─ GET api.github.com/...     http.client
├─ chat nemotron-3.5-lightning
├─ execute_tool get_latest_release
└─ chat nemotron-3.5-lightning  the answer
```

Parline adds `parline.*` attributes to those spans. Six of them carry the story (the full
list is in the [README](https://github.com/kaustubh76/parline#what-lands-in-sentry)):

| Attribute | On | What it says |
|---|---|---|
| `parline.outcome` | tool span | what the call really returned: `ok`, `notfound`, `empty`, `ratelimit`, ... |
| `parline.verdict` | agent span | `on_par`, `over_par`, `far_over_par`, or `blind` (the run failed and spent money anyway) |
| `parline.par` | agent span | what a clean run of this task costs |
| `parline.over_par.usd` | agent span | how far above par this run was |
| `parline.dominant` | agent span | the part of the over-par split that took most of it |
| `parline.top_span` | agent span | the span that carried most of the excess |

**Par** is what a clean run of this agent on this task costs: the median of its own recent
healthy runs, priced at the market rate for the exact tokens, with a 90% bootstrap interval.

The **over-par split** divides whatever a run spent above par into five parts that add up
exactly: **failure** (a failed run bought nothing, so its whole cost), **waste** (turns spent
only on retrying the same tool), **detour** (more turns than par), **bloat** (heavier turns
than par) and **provider** (the host charged more or less than the market rate).

Two things in this setup are easy to miss:

- **On a free model, Sentry's own cost panels read $0.** On a paid model Parline writes the
  billed amount into Sentry's `gen_ai.cost.total_tokens`. On the free endpoint the bill is
  $0, so Sentry's cost views show $0.000000 on all 74 model calls of the collection. Parline's
  market cost for the same calls, on the agent spans, is $0.000443 (v1), $0.000736 (v2) and
  $0.000756 (v3), and Sentry's sums of those attributes match the run log to the last digit.
- **Hidden tool failures become visible.** A GitHub tool that returns
  `{"message": "Not Found"}` without raising has span status `ok`, so Sentry counts it as a
  success. Parline classifies the body as `notfound`. 1 call like that was hidden in the
  collection.

## What the Traces Showed

### How the agent performs

Across 8 runs per release, every run answered correctly and no path was broken. Against par:

<!-- SCREENSHOT 1: Sentry AI Agents overview for environment:challenge (p50 latency, tokens per run, cost) -->

| | v1 | v2 | v3 |
|---|---|---|---|
| success rate | 8 (100%) | 8 (100%) | 8 (100%) |
| spend per successful run | $0.000055 | $0.000092 | $0.000095 |
| over par (excess) | $0.000055 | $0.00022 | $0.00015 |
| median ratio to par | 0.88x (n=7) | 1.34x (n=8) | 1.06x (n=8) |
| biggest part of the over-par split | none | detour $0.000016/run | detour $0.0000096/run |

### What went wrong

No run failed, so the cost came from the path. In v1, 5 of 8 release questions went straight
to `get_latest_release`, and it worked. v3's rule "always search first" puts a `search_repos`
call in front of every answer: 6 of 8 v3 runs took `search_repos > get_latest_release >
answer`, and two searched more than once. The over-par split books those extra turns as
detour: −$0.0000041 per priced run in v1, $0.0000096 in v3. The most expensive runs opened
Parline's over-par issue in Sentry, on the span that carried most of the excess: 2.2x par,
$0.000089 over par, "mostly extra turns beyond par".

<!-- SCREENSHOT 2: a v3 trace with the extra search_repos span; the agent span's parline.* attributes visible (trace f6c5134993854ef9b0312378e59d5f73) -->
<!-- SCREENSHOT 3: the over-par issue (PARLINE-3) filtered to environment:challenge -->

### How I fixed it

The statement compares v1 with v3 at the same prices: spend per success went from $0.000055
to $0.000095, **+71% (90% interval: +33% to +122%, significant)**. The fix that grounds every
v3 answer in a search made each answer cost about 1.7 times as much, and the over-par split
says the extra money went to detour and bloat, not to failure or waste. No Spend Regression
issue fired: the detector waits for 30 baseline runs before it compares, and the free tier
gave each release 8. The interval above is the evidence instead.

```
PARLINE STATEMENT  repo-scout  repo-scout@v1 → repo-scout@v3  (prices as of 2026-12-20T11:06:43Z)

                       repo-scout@v1   repo-scout@v3   change
runs                               8               8
success                     8 (100%)        8 (100%)   success = path not broken
spend                       $0.00044        $0.00076   over 8 → 8 priced runs
spend/success              $0.000055       $0.000095   +71%  (90%: +33% to +122%, significant)
over par (excess)          $0.000055        $0.00015
blind share                       0%              0%   (failure + waste) / spend
median ratio to par      0.88x (n=7)     1.06x (n=8)

biggest mover         detour +$0.000014/run (n=8 → 8)
```

## Traces and Screenshots

<!-- SCREENSHOT 4: Explore, over par by cause, grouped by release -->
<!-- SCREENSHOT 7: Conversations with running totals -->
<!-- SCREENSHOT 8: Hidden tool failures table on the dashboard -->

Every number in this post comes from the run log and statement in
`evidence/collection-2026-12-28/`, and `tools/sentry_check.py` checked them against Sentry:
32 of 32 checks pass (`evidence/sentry-check-challenge-2026-12-28.md`).

## Demo

<!-- VIDEO: - Video (90 seconds): link; must play when logged out -->
- Repository: https://github.com/kaustubh76/parline (MIT). `make test` runs 2,629 tests with
  no network; `make offline` runs the whole pipeline with a scripted model and a fake GitHub.

## Bonus

- **Conversations.** Every run carries `gen_ai.conversation.id`, and Parline keeps running
  totals per conversation on the agent span (`parline.conversation.spend`, `.runs`,
  `.blind_spend`, `.over_par`).
- **Broken tool calls.** 1 tool call failed while its span said ok. The dashboard's "Hidden
  tool failures" table lists them by tool and outcome.
- **Wasted tokens, in dollars.** The `waste` part of the over-par split is the money spent
  on turns that only retried the same tool: $0.0000 per priced run in all three releases.

## Limitations

- Parline prices model tokens only. Tool fees, search APIs and GPU time are not included,
  and cached-input discounts are not applied.
- The market is OpenRouter's host list. A model it does not list is `unpriced`. For this
  model the snapshot holds one listing (OpenRouter's catalog price), so "market" here means
  that one price.
- Outcome rules are deterministic, not an LLM judge. A grounded but wrong answer counts as a
  success. Custom classifiers per tool cover domain rules; Repo Scout uses one, so that "this
  repo has no releases" counts as an answer rather than a failure.
- Par needs a task label. Mixing tasks under one label gives a meaningless par.
- State is per process. In a real Sentry feature it would live server-side.
- 8 runs per release is small. Spend Regression needs 30 baseline runs to compare at all,
  and even at 40 per release it is weak for changes under about +50% (simulation numbers in
  the README). More runs per release is the remedy.
- Parline observes and reports; it does not stop a run.

## Credits

Built on the Sentry Python SDK. Price data from OpenRouter's public models and endpoints
API (snapshot of 2026-12-20T11:06:43Z). Parline reuses ideas and code from my earlier
prototype (Pathprint path fingerprints and a first Parline hook), included in the
repository under `prototype/`.

#sentrychallenge
