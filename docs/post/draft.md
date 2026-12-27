---
title: "⟦pick after the collection: see the author note below⟧"
published: false
tags: sentrychallenge, ai, python, observability
---

<!--
AUTHOR NOTES (HTML comments do not render on DEV; delete them before publishing).

Every number is a placeholder ⟦file: field⟧ naming the evidence file it must come from.
Fill them from the 120-run collection (environment "challenge") ONLY: never from the pilot,
offline, wiring or wiring-llm runs (spec 14.4, 18). Then search this file for "⟦" until
there are none left.

`make numbers DIR=evidence/collection-<date>` writes post-numbers.md into that folder: every
data placeholder's value with its source, the title the data supports (criteria below) with
the counts behind it, the spec 15.3 fallbacks that apply, and the most expensive broken runs
for "What went wrong". It fails on any environment but "challenge", on mixed or live price
dates, and when statement.txt no longer matches the run log. On the pilot,
`make numbers DIR=out/pilot-2 ENV=pilot` previews the story (never quote it).

Title (spec 15.1), pick the one the collection supports:
  A. "My agent's v2 looked cheaper. Sentry, with Parline, showed each success cost more."
     Use if v2's README shortcut shows up and the statement's v1 → v2 change in spend per
     success is significant.
  B. "My agent's fix made every answer cost ⟦x%⟧ more. Sentry showed me where the money went."
     Use if, as in the fake-GitHub preview, v1's guesses mostly succeed and v3's mandatory
     search_repos step shows up as detour (evidence/wiring-llm-2026-12-22.md).
  C. "What should this agent run have cost? Par and shortfall for Sentry Agent Tracing"
     Neutral; fits any outcome.

Two concepts only, each defined once in one sentence: par, and the over-par split.
Everything else links to the README.
-->

## What I Built

**Repo Scout** is a small research agent that answers questions like "what is the latest
release of vLLM?" and "is there an open issue about a memory leak in Bun?". It calls an
open-weight model (`nvidia/nemotron-3.5-lightning`, on OpenRouter's free endpoint) and four
GitHub tools. I shipped it in three releases, each with a different prompt and tool behaviour,
and traced all of them with Sentry.

The free endpoint billed $0 for every call, and that is a trap for any cost tool: a $0 bill
says nothing about whether a release got better or worse. Parline judges each call at the
market price of the same model when you pay for it (OpenRouter's catalog price, from the
price snapshot of ⟦src/parline/data/snapshot.json: asof⟧), so the releases can still be
compared. The free tier also capped the collection at 50 model calls a day: ⟦runs⟧ runs over
two days, ⟦statement.txt: runs per release⟧ per release, not the 40 per release I had
planned. Everything below is what those runs show, with the intervals that size allows.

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

- **Sentry's cost panels show the real bill.** OpenRouter returns the billed amount for each
  call. Parline writes it into Sentry's own `gen_ai.cost.total_tokens`, and Sentry keeps it.
  ⟦re-verify on the collection: evidence/sentry-check-challenge-<date>.md, cost table⟧
- **Hidden tool failures become visible.** A GitHub tool that returns
  `{"message": "Not Found"}` without raising has span status `ok`, so Sentry counts it as a
  success. Parline classifies the body as `notfound`.
  ⟦evidence/collection-<date>/runs.jsonl: sum of hidden_tool_failures⟧ calls like that were
  hidden in the collection.

## What the Traces Showed

<!-- Fill from evidence/collection-<date>/statement.txt and the dashboard. Keep each claim
next to the file it comes from. If the planned story does not appear, follow spec 15.3:
lead with what the model actually did, and say "no regression, and here is the interval
that says so" rather than inventing one. -->

### How the agent performs

Across ⟦statement.txt: runs per release⟧ runs per release, Sentry's Agents dashboard shows
⟦screenshot 1: p50 latency, tokens per run, total cost⟧. Against par:

| | v1 | v2 | v3 |
|---|---|---|---|
| success rate | ⟦statement: success⟧ | ⟦⟧ | ⟦⟧ |
| spend per successful run | ⟦statement: spend/success⟧ | ⟦⟧ | ⟦⟧ |
| over par (excess) | ⟦statement: over par⟧ | ⟦⟧ | ⟦⟧ |
| median ratio to par | ⟦statement: median ratio⟧ | ⟦⟧ | ⟦⟧ |
| biggest part of the over-par split | ⟦statement: shortfall per priced run⟧ | ⟦⟧ | ⟦⟧ |

### What went wrong

<!-- Variant A (planned): v2's README shortcut. A run answered from a stale README version,
the path verdict is "broken" (ungrounded_answer), the Blind spend issue opened on the most
expensive model call. Show screenshot 2 (trace, top_span selected) and 3 (the issue).

Variant B (the fake-GitHub preview): no release failed often; the cost came from the path.
v3's rule "always search first" adds a turn to every run, and the over-par split shows it as
detour. Show the v3 trace next to a v1 trace with the extra search_repos span. -->

⟦one paragraph: the real failure the collection shows, with its trace (screenshot 2) and the
issue that opened on it (screenshot 3)⟧

### How I fixed it

⟦statement.txt: the v1 → v3 diff in spend per success, with its 90% interval, and whether
it is significant⟧. ⟦If a Spend Regression issue fired: its title and screenshot 6. If not,
say so and show the interval instead.⟧

## Traces and Screenshots

<!-- docs/post/screenshots.md lists where each one is taken and what its caption says. -->

1. ⟦AI Agents overview with real cost⟧
2. ⟦A broken run's trace, the costly span selected, its parline.* attributes visible⟧
3. ⟦The Blind spend issue⟧
4. ⟦Explore: over par by cause, grouped by release⟧
5. ⟦The statement and diff in the terminal⟧
6. ⟦The Spend Regression issue, if it fired⟧
7. ⟦Conversations with running totals⟧
8. ⟦Hidden tool failures table⟧

## Demo

- Video (90 seconds): ⟦link; must play when logged out⟧
- Repository: https://github.com/kaustubh76/parline (MIT). `make test` runs ⟦make test: the count it prints⟧ tests with
  no network; `make offline` runs the whole pipeline with a scripted model and a fake GitHub.

## Bonus

- **Conversations.** Every run carries `gen_ai.conversation.id`, and Parline keeps running
  totals per conversation on the agent span (`parline.conversation.spend`, `.runs`,
  `.blind_spend`, `.over_par`). ⟦screenshot 7⟧
- **Broken tool calls.** ⟦runs.jsonl: hidden_tool_failures total⟧ tool calls failed while
  their span said ok. The dashboard's "Hidden tool failures" table lists them by tool and
  outcome. ⟦screenshot 8⟧
- **Wasted tokens, in dollars.** The `waste` part of the over-par split is the money spent
  on turns that only retried the same tool: ⟦statement.txt: waste per priced run, per
  release⟧.

## Limitations

- Parline prices model tokens only. Tool fees, search APIs and GPU time are not included,
  and cached-input discounts are not applied.
- The market is OpenRouter's host list. A model it does not list is `unpriced`.
- Outcome rules are deterministic, not an LLM judge. A grounded but wrong answer counts as a
  success. Custom classifiers per tool cover domain rules; Repo Scout uses one, so that "this
  repo has no releases" counts as an answer rather than a failure.
- Par needs a task label. Mixing tasks under one label gives a meaningless par.
- State is per process. In a real Sentry feature it would live server-side.
- Spend Regression is weak at 40 runs per release for changes under about +50%. The
  simulation numbers are in the README. More runs per release is the remedy.
- Parline observes and reports; it does not stop a run.

## Credits

Built on the Sentry Python SDK. Price data from OpenRouter's public models and endpoints
API (snapshot of ⟦src/parline/data/snapshot.json: asof⟧). Parline reuses ideas and code from
my earlier prototype (Pathprint path fingerprints and a first Parline hook), included in the
repository under `prototype/`.
⟦team handles, if any⟧ #sentrychallenge
