# Parline: Build Specification

**Status:** ready for build · **Version:** 1.0 (2026-12-21)
**Target:** DEV × Sentry Agent Tracing Challenge
**Hard deadline:** Sun 27 Dec 2026, 11:59 PM PST = **Mon 28 Dec 2026, 13:29 IST**
**Internal deadline:** Sun 27 Dec 2026, 23:00 IST (14.5 hours of buffer)

This document is the single source of truth for what Parline is, how it works,
what to build, in which order, and how to know each part is done. It contains
no implementation code. The companion repository skeleton (`parline-skeleton/`)
holds the module layout, interfaces, data contracts and acceptance tests that
this document describes.

How to use it:
1. Read sections 1–3 once to understand the product.
2. Keep sections 5–7 open while implementing; they are the contracts.
3. Work through section 10 (execution plan) in order; each step has a
   definition of done and the tests that prove it.
4. Do section 11 (Sentry verification spike) **before** writing product code.

---

## Table of contents

1. Problem
2. Product definition
3. Concepts and glossary
4. Architecture
5. Data contracts
6. Algorithms
7. Configuration
8. Demo agent: Repo Scout
9. Repository layout
10. Execution plan (when to build what)
11. Sentry verification spike (do first)
12. Test plan
13. Dashboards and alerts
14. Data collection protocol
15. The submission post and demo video
16. Risk register
17. Limitations and non-goals
18. Pre-submission review checklist
- Appendix A: worked example of the shortfall ledger
- Appendix B: measured detector behaviour
- Appendix C: open questions to verify on day one

---

## 1. Problem

Sentry Agent Tracing records every model call, tool call and token, and shows
an estimated cost. That cost is a price-list lookup:

- Sentry looks the model name up in models.dev and OpenRouter. **If the name
  does not match, the cost is zero.** This hits local, self-hosted, renamed and
  very new models. In the current challenge, more than ten entries show an
  empty "Estimated Cost" panel or a hand-typed "illustrative" price.
- The estimate answers **"what did this run cost?"** It never answers
  **"what should it have cost?"** A run that loops three times and a clean
  run look the same in a cost chart, except one is taller.
- Sentry opens **Endpoint Regression** and **Function Regression** issues when
  p95 latency rises and stays up. Nothing watches the number that matters for
  an agent: **spend per successful run**. A release that makes each run
  cheaper but fails more often looks like an improvement on every cost chart.

Who feels this: any team running an agent in production that pays per token,
especially with open-weight models served by many hosts at very different
prices (the same 27B model is sold by 24 hosts; input prices range from
$0.035 to $0.99 per million tokens, a 28× spread, in the recorded snapshot).

## 2. Product definition

**One line:** Sentry tells you what an agent run cost. Parline tells you what
it should have cost, and which span the rest of the money went to.

**Form factor:** a Python library that plugs into the Sentry Python SDK (3.x)
through the `before_send_span` option. No server, no database, no extra
service. One line to enable, one attribute per run to label the task.

**What it does, in order of importance:**

| # | Capability | Priority |
|---|---|---|
| 1 | **Par**: learns what a clean run of each task costs, from your own traces, with a confidence interval | Must |
| 2 | **Shortfall ledger**: splits each run's cost above par into five named causes that always add up, and names the span that carries most of it | Must |
| 3 | **Blind-spend and over-par issues** in Sentry, grouped by (agent, task, cause), opening on the costly span | Must |
| 4 | **Market marks**: prices every model call at per-host market rates (best host, market mid), records the real billed cost when the provider returns it | Must |
| 5 | **Release statement** CLI: spend per successful run per release with a bootstrap interval and a significance verdict | Must |
| 6 | **Spend Regression issue**: Sentry-style regression issue for spend per successful run, per task, per release | Should |
| 7 | **Conversation running totals** on every agent span | Could |
| 8 | **Host scorecard**: spend per successful run by serving host | Could |

**Principles (non-negotiable):**
- **Deterministic.** No LLM judge anywhere. Every number can be recomputed from
  the spans and the price snapshot.
- **Never invent a cost silently.** Writing into Sentry's own `gen_ai.cost.*`
  fields is opt-in. Market-equivalent prices for local models live in
  `parline.*` attributes and are labelled with their basis.
- **Extend Sentry, never replace it.** Outputs are span attributes, Sentry
  issues and Explore queries. No custom UI.
- **Never break the host application.** Every hook path is exception-safe,
  bounded in memory, and never re-enters itself.
- **A bad release cannot move its own benchmark.** Par learns only from clean
  runs.

## 3. Concepts and glossary

| Term | Definition |
|---|---|
| **Run** | One `gen_ai.invoke_agent` span and everything under it. |
| **Task** | A class of runs that should cost about the same, set by the app as the `parline.task` attribute on the agent span (e.g. `release_lookup`). Missing → `default`. |
| **Step** | A model call (`gen_ai.chat`), a tool call (`gen_ai.execute_tool`) or a sub-agent inside a run. |
| **Tool outcome** | Semantic result of a tool call: `ok`, `empty`, `notfound`, `ratelimit`, `denied`, `invalid`, `timeout`, `error`. A call that returned `{"message": "Not Found"}` with span status ok is `notfound`. |
| **Path** | The ordered sequence of tool outcomes plus the final model outcome, normalised (section 6.2). |
| **Path verdict** | `healthy`, `degraded` or `broken`, from named motifs (section 6.3). |
| **Mark** | The price of one model call's tokens: at the **market mid** (median across hosts), at the **best host**, and **paid** (the real billed cost or the known host's price). |
| **Clean run** | Path verdict `healthy` and every model call priced. Only clean runs teach par. |
| **Par** | Median marked cost of the recent clean runs of a (agent, task), with a 90% bootstrap interval. |
| **Provisional par** | Par from fewer than `min_runs` clean runs. Reported, never used to raise issues. |
| **Over-par** | Actual cost minus par, for a successful run. |
| **Shortfall components** | `failure`, `waste`, `detour`, `bloat`, `provider` (section 6.6). Always sum to over-par. |
| **Blind spend** | The whole cost of a run whose path verdict is `broken`: money that bought nothing. |
| **Spend per success** | Total spend of a set of runs ÷ number of successful (not broken) runs in it. |
| **Spend Regression** | A release whose spend per success is confidently above the previous release's by more than a threshold. |

## 4. Architecture

### 4.1 Data flow

```
 your agent code                       Sentry SDK 3.x                      Sentry
 ───────────────                       ──────────────                      ──────
 invoke_agent span ─┐
   chat span ───────┼──► span ends ──► before_send_span(Parline) ──► span batcher ──► ingest
   execute_tool ────┘                    │
                                         ├─ model span:  resolve model → mark price → write parline.* (+ optional gen_ai.cost.*)
                                         ├─ tool span:   classify outcome → write parline.outcome
                                         ├─ buffer step under its trace
                                         └─ agent span:  collect its steps → path + verdict → par lookup →
                                                         ledger → write parline.* on agent span →
                                                         maybe capture issue(s) → update par / regression state →
                                                         append run record (JSONL)
```

### 4.2 Why `before_send_span`

In SDK 3.x every span is streamed when it ends. `before_send_span` receives
each span's JSON on its way out and may modify it (it cannot drop it). Child
spans always end before their parent, so when the agent span arrives, all its
model and tool spans have already been seen. This gives a complete view of the
run **before** the agent span is sent, so run-level results can be written
onto the agent span itself.

### 4.3 Components

| Component | Responsibility | Pure? |
|---|---|---|
| `path.classify` | Tool outcome and final model outcome from span attributes | yes |
| `path.signature` | Canonical, low-cardinality path string and id | yes |
| `path.motifs` | Named failure shapes → path verdict | yes |
| `pricing.feed` | Price snapshot / live fetch → `Quote` per model | I/O |
| `pricing.resolve` | Raw model name → market model id, with confidence | yes |
| `pricing.mark` | Tokens × quote → `Mark` | yes |
| `accounting.par` | Par estimation and persistence | state |
| `accounting.ledger` | Shortfall decomposition | yes |
| `detect.regression` | Spend Regression detection and persistence | state |
| `detect.issues` | Builds Sentry issue events (no sending) | yes |
| `hook` | Orchestration, buffering, thread safety, sending | glue |
| `report.statement` / `report.hosts` | Offline statements from the run log | yes |
| `store` | Atomic JSON persistence | I/O |

Rule: everything marked "pure" takes plain data and returns plain data, so it
is unit-testable with no Sentry, no network and no clock.

### 4.4 Concurrency and safety (lessons already learned)

1. **Re-entrancy.** Sentry auto-instruments `httpx` and `http.client`. A network
   call made inside the hook creates a span; when that span ends it calls the
   hook again. If the hook holds a non-reentrant lock, the process deadlocks.
   Required: a thread-local "busy" flag that makes the hook return re-entrant
   spans untouched, a re-entrant lock, and pricing work done **outside** the lock.
2. **Stray spans.** Live price fetches must run on a worker thread **inside a
   fresh scope whose current span is cleared**. Sentry's threading integration
   copies the caller's scope into new threads, so a worker thread alone is not
   enough. Acceptance: a live fetch during a run produces zero spans whose name
   contains `openrouter`.
3. **Bounded memory.** The per-trace buffer is an LRU of at most 2,000 traces.
   Conversation totals: at most 5,000 conversations.
4. **Never raise.** Any exception inside the hook is swallowed and the span is
   returned unchanged. A failing price feed degrades to "unpriced", never to a
   crash.
5. **Determinism.** Bootstrap seeds come from a stable hash (CRC32 of the key),
   never Python's salted `hash()`.

### 4.5 Where state lives

| State | Store | Bound |
|---|---|---|
| Par runs per (agent, task) | `out/par.json` | last 200 clean runs per key |
| Regression runs per (agent, task, release) | `out/regressions.json` | last 200 per release |
| Price cache | `out/prices.json` | refreshed hourly in live mode |
| Run log | `out/runs.jsonl` | append-only |

All writes are atomic (write to a temporary file in the same directory, then
rename). Production note for the post: in a real Sentry feature this state
would live server-side; the library keeps it locally to stay dependency-free.

## 5. Data contracts

### 5.1 Input: what Parline needs on spans

| Span | Attribute | Required | Use |
|---|---|---|---|
| all | `sentry.op` | yes | routing: `gen_ai.invoke_agent`, `gen_ai.chat` (also `gen_ai.generate_content`, `gen_ai.text_completion`), `gen_ai.execute_tool` |
| agent | `gen_ai.agent.name` | yes | par key |
| agent | `parline.task` | recommended | par key; `default` if missing. With an integration's agent spans, `sentry_sdk.set_attribute("parline.task", …)` puts it on every span in scope |
| agent | `gen_ai.conversation.id` | optional | conversation totals (set via `sentry_sdk.ai.set_conversation_id`) |
| agent | `gen_ai.response.text` / `gen_ai.output.messages` | optional | an empty final output marks a silent end when the last model span recorded no reply (6.2) |
| chat | `gen_ai.request.model` / `gen_ai.response.model` | yes | resolver input (response wins) |
| chat | `gen_ai.provider.name` | yes | host match, local detection |
| chat | `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` | yes | marks |
| chat | `gen_ai.output.messages`, or `gen_ai.response.text` + `gen_ai.response.tool_calls` | yes | final outcome (answer / tool call / handoff / silent); the second pair is what Sentry's OpenAI, OpenAI Agents, LangChain, LiteLLM and Google GenAI integrations write |
| chat | `gen_ai.response.finish_reasons` | optional | truncated detection |
| chat | `parline.billed_usd` | optional | real billed cost if the provider returned one |
| chat | `parline.served_by` | optional | the host that actually served the call |
| tool | `gen_ai.tool.name` | yes | path |
| tool | `gen_ai.tool.call.arguments` | yes | same-args and guessing motifs |
| tool | `gen_ai.tool.call.result` | yes | outcome classification |
| tool | `http.response.status_code` | recommended | outcome classification (fixes error bodies without keywords) |
| tool | `error.type` + span status | when failed | outcome classification |

### 5.2 Output: model span (`gen_ai.chat`)

| Attribute | Type | Unit | Set when |
|---|---|---|---|
| `parline.priced` | bool | | always |
| `parline.model_id` | string | | resolved |
| `parline.match` | string | `method:confidence` | resolved |
| `parline.mark.asof` | string | ISO-8601 UTC | priced |
| `parline.hosts` | int | count | priced |
| `parline.cost.mid` | float | USD | priced |
| `parline.cost.best` | float | USD | priced |
| `parline.best_host` | string | | priced |
| `parline.best_host.quantization` | string | e.g. `fp8` | priced |
| `parline.cost.paid` | float | USD | billed cost known, or host known |
| `parline.cost.paid_basis` | string | `billed` / `host_price` | with `cost.paid` |
| `parline.host` | string | | host known |
| `parline.provider_gap` | float | USD (paid − mid) | with `cost.paid` |
| `gen_ai.cost.input_tokens`, `gen_ai.cost.output_tokens`, `gen_ai.cost.total_tokens` | float | USD | **only if `write_cost` allows** (section 7) |
| `parline.cost.basis` | string | `billed` / `host_price` / `market_mid_equivalent` | with `gen_ai.cost.*` |

### 5.3 Output: tool span (`gen_ai.execute_tool`)

| Attribute | Type | Meaning |
|---|---|---|
| `parline.outcome` | string | one of the eight outcomes |
| `parline.failed` | bool | outcome ≠ `ok` |

### 5.4 Output: agent span (`gen_ai.invoke_agent`)

| Attribute | Type | Meaning |
|---|---|---|
| `parline.task` | string | task used |
| `parline.verdict` | string | `on_par` ≤1.25× · `over_par` <2× · `far_over_par` ≥2× · `blind` · `no_par_yet` · `unpriced` |
| `parline.path.id` | string | `pp_` + 10 hex chars |
| `parline.path.signature` | string | normalised path |
| `parline.path.verdict` | string | `healthy` / `degraded` / `broken` |
| `parline.path.motifs` | string | comma list or `none` |
| `parline.tool_calls`, `parline.failed_tool_calls`, `parline.hidden_tool_failures` | int | hidden = failed but span status ok |
| `parline.cost.mid` | float USD | run cost at market mid |
| `parline.cost.actual` | float USD | mid + provider gap |
| `parline.par`, `parline.par.lo`, `parline.par.hi` | float USD | par and 90% interval |
| `parline.par.n` | int | clean runs behind par |
| `parline.par.provisional` | bool | n < min_runs |
| `parline.over_par.usd` | float USD | ledger total |
| `parline.c.failure` … `parline.c.provider` | float USD | components |
| `parline.ratio`, `parline.efficiency` | float | actual/par, par/actual |
| `parline.dominant` | string | largest positive component or `none` |
| `parline.top_span` | string | span id carrying most of the excess |
| `parline.duration_over_par_s` | float s | wall time above par's |
| `parline.host` | string | host serving most calls |
| `parline.conversation.spend`, `.runs`, `.blind_spend`, `.over_par` | float/int | running totals |

### 5.5 Output: Sentry issues

All issues are captured as error events with `logger: parline`, an explicit
`fingerprint`, and a `contexts.trace` that links them into the run's trace.

| Issue | Trigger | Fingerprint | Level | Title template | Trace link |
|---|---|---|---|---|---|
| **Blind spend** | path verdict `broken` and ≥1 priced call | `["parline", agent, task, "failure"]` | error | `[{agent}/{task}] blind spend: the run failed and {cost} bought nothing` | the most expensive model span |
| **Over par** | non-provisional par and ratio ≥ `over_par_issue_ratio` | `["parline", agent, task, dominant]` | warning | `[{agent}/{task}] {ratio}x par: {over} over par, {cause phrase}` | `top_span` |
| **Spend Regression** | section 6.9 | `["parline-regression", agent, task, release]` | warning | `Spend Regression [{agent}/{task}]: spend per successful run {+x%} in {release}` | the agent span that triggered the check |

Tags on every issue: `parline.task`, `parline.verdict` or `parline.kind`,
`parline.dominant` or `parline.driver`, `gen_ai.agent.name`, and
`conversation_id` when present. Contexts: `parline` (actual, par, interval,
runs behind par, over-par, ratio, dominant, top span, path, price snapshot
time), `parline_shortfall` (five components), or `spend_regression`
(baseline, before/after spend per success, change, interval, success rates,
driver, run counts).

### 5.6 Run record (JSONL, one line per agent run)

| Field | Type |
|---|---|
| `ts`, `duration_s` | float |
| `release`, `environment` | string |
| `agent`, `task` | string |
| `path_id`, `signature`, `path_verdict`, `motifs` | string, string, string, list |
| `tool_calls`, `failed_tool_calls`, `sentry_tool_errors` | int |
| `tokens_total` | int |
| `cost_mid`, `cost_actual`, `par`, `par_provisional` | float / bool / null |
| `over_par`, `ratio`, `dominant`, `components`, `coverage` | float, float, string, object, float |
| `verdict`, `top_span`, `host` | string |
| `trace_id`, `span_id`, `conversation_id` | string |
| `conversation_spend`, `regression` | float / null |

### 5.7 Price snapshot (bundled JSON)

`{ source, asof, catalog: [ {id, hf, name, prompt, completion, open_weight} ], endpoints: { model_id: [ {provider, tag, prompt, completion, quantization, uptime_30m} ] } }`.
Prices are USD per token, as strings, exactly as OpenRouter returns them. The
skeleton ships the snapshot recorded on 2026-12-20 (479 models; per-host
prices for 9 open-weight models, 4 to 62 hosts each).

## 6. Algorithms

### 6.1 Tool outcome classification (first matching rule wins)

1. **Custom classifier** for this tool name returns a value → use it.
2. `http.response.status_code` present and ≥ 400 → map: 404 `notfound`;
   429 `ratelimit`; 401/403 `denied` unless the body mentions rate limit;
   400/422 `invalid`; 408/504 `timeout`; anything else `error`.
3. Span status not ok → classify `error.type` + status message + result text
   with the keyword rules below; no keyword → `error`.
4. Result parses to an object that is **error-shaped**: numeric
   `status`/`status_code`/`code` ≥ 400 (mapped as in rule 2); `ok: false` or
   `success: false`; a non-empty `error`/`errors`/`exception` key; or only the
   keys `message`, `documentation_url`, `status` (GitHub's error body) →
   keyword rules, default `error`.
5. Result text starts with `error`, `exception`, `traceback`, `<!doctype html`,
   `<html` → keyword rules, default `error`.
6. Result is empty: null, `""`, `[]`, `{}`, or an object whose `items`/
   `results`/`data`/`hits`/`records`/`rows` list is empty, or
   `total_count`/`count` is 0 → `empty`.
7. Otherwise `ok`.

Keyword rules (case-insensitive, checked in this order): rate limit / too many
requests / 429 / quota exceeded → `ratelimit`; time out / timed out /
deadline exceeded → `timeout`; not found / 404 / no such / does not exist /
unknown repo|user|id → `notfound`; forbidden / unauthorized / permission
denied / 401 / 403 / bad credentials → `denied`; invalid / validation /
missing required / schema / unprocessable / 422 / bad request / 400 →
`invalid`. Word boundaries apply at the **start** only, so exception names like
`RateLimited`, `TimeoutException` and `NotFound` match.

Known gap the HTTP-status rule closes: a 403 whose body says "access to this
repository is not enabled" contains no keyword and was classified `ok`.

### 6.2 Final model outcome

From the **last** model span of the run: status not ok → `crash`; finish
reason contains `length`/`max_tokens` → `truncated`; output contains a tool
call → `toolcall` (the step budget ran out before the tool ran; rendered as
`budget` in the path); no text → `silent`; else `answer`.

*Amended 2026-12-26 (Sentry's integrations, measured on sentry-sdk 3.1.0):*
- **Where the reply is.** Anthropic and Pydantic AI write `gen_ai.output.messages`.
  OpenAI, OpenAI Agents, LangChain, LiteLLM and Google GenAI write
  `gen_ai.response.text` and `gen_ai.response.tool_calls` instead, and the OpenAI
  integration writes no finish reason. The output is read from whichever is
  present; `gen_ai.output.messages` wins.
- **Handoffs.** If every tool the last call asks for is a handoff tool
  (`handoff_prefixes`, default `transfer_to_` and `transfer_back_to_`), the ending
  is `handoff`, not `budget`. It carries no motif, and a clean handoff run teaches
  par, so a router agent gets one.
- **Empty final reply.** If the last model span recorded no reply at all, but the
  agent span records an empty final output, the ending is `silent`. The OpenAI
  Agents SDK records it that way.
- **Nothing recorded.** If no reply was recorded anywhere (output collection off),
  the ending is still decided by the finish reason, or `answer`.

### 6.3 Path signature

1. Order steps by start time. Model calls are not path tokens; only tool and
   sub-agent steps are, each as `name:outcome` (`agent[name]:ok|degraded|error`).
2. Run-length encode consecutive identical tokens with **bucketed** counts:
   1, 2, `3-5`, `6+`. A 7-step loop and a 40-step loop must produce the same
   signature.
3. Fold repeating two-token cycles of length ≥ 2 repetitions into
   `(a|b)x{bucket}`.
4. Append the terminal outcome as `=>{answer|budget|truncated|silent|crash|nomodel}`.
5. Join with ` > `. Path id = `pp_` + first 10 hex chars of SHA-1 of
   `agent + NUL + signature`.

Example: `get_latest_release:notfoundx2 > search_repos:ok > get_latest_release:ok > =>answer`.

### 6.4 Motifs and path verdict

| Motif | Rule | Verdict class |
|---|---|---|
| `crash` | terminal `crash` or agent span status not ok | broken |
| `silent_end` | terminal `silent` | broken |
| `budget_exhausted` | terminal `toolcall` or `truncated` | broken |
| `answered_without_data` | terminal `answer`, ≥1 tool call, none `ok` | broken |
| `ungrounded_answer` | terminal `answer`, evidence tools configured for the agent, none of them `ok` | broken |
| `retry_loop` | ≥3 consecutive calls to one tool with ≥ (n−1) failures | degraded |
| `arg_guessing` | one tool failed with ≥2 distinct argument sets | degraded |
| `same_args_retry` | a call re-sent with identical arguments after it failed | degraded |
| `oscillation` | the signature contains a folded cycle | degraded |
| `dead_tool` | a tool called ≥2 times in the run, never `ok` | degraded |

Verdict = `broken` if any broken motif, else `degraded` if any degraded motif,
else `healthy`. Motifs are listed most severe first.

### 6.5 Model resolution

Goal: map any model string to a market id, and **refuse** rather than guess.
1. Alias map (user-provided) → confidence 1.0.
2. Exact catalog id (lowercase) → 1.0.
3. Hugging Face id match → 0.98.
4. Fuzzy: strip known prefixes (`accounts/fireworks/models/`, `openrouter/`,
   `ollama/`, …), keep the last path segment, turn `:` and `_` into `-`, turn
   `3p8` into `3.8`, drop `.gguf`, then tokenise on `-`, `/`, spaces. Drop noise
   tokens (`instruct`, `it`, `chat`, `latest`, quantisation tags like `q4`,
   `fp8`, `awq`, single letters). Split `qwen3.8` into `qwen`, `3.8`. Size
   tokens (`27b`, `e4b`, `500m`) are special.
   - If the query has a size token, a candidate must have an overlapping size token.
   - If the query has no size token, a candidate may carry no token the query
     lacks: picking one variant would be a guess (`gemma3` → gemma-3-4b while 12b
     and 27b exist; `qwen3.6` → qwen3.6-plus). Added 2026-12-22 after the code
     review; no variant of a real catalog id changes (1,432 checked).
   - Score = Jaccard similarity of token sets; ties go to the shorter id.
   - Accept if score ≥ 0.6, else unresolved.
5. Skip catalog variants that contain `:` (`:free`, `:batch`).
Acceptance: 0 wrong mappings across Ollama-style variants of every sized
catalog id (measured on the bundled snapshot: 67 tested, 0 wrong, 0 missed).

### 6.6 Marks (per model call)

For input tokens `i` and output tokens `o`, and each priced host `h` with prices
`p_in(h)`, `p_out(h)` (free hosts, price 0/0, and "variable" prices, −1, are
excluded):
- `cost(h) = i × p_in(h) + o × p_out(h)`
- `mid = median over hosts of cost(h)` (computed on the exact token mix, not on
  median prices)
- `best = min over hosts of cost(h)`, remembering the host and its quantisation
- `paid` = the provider-billed cost if the span carries `parline.billed_usd`;
  else the price of the matched serving host if known; else none. Local
  providers (`ollama`, `llama.cpp`, `lmstudio`, `vllm-local`, `local`, `mlx`)
  never have a paid price.
If no per-host prices exist, fall back to the catalog headline price as a
single host named `catalog`.

### 6.7 Par

- Key: `agent/task`. Window: last 200 clean runs.
- `par.cost = median(run marked cost)`; `par.calls = median(model calls)`;
  `par.duration = median(wall time)`.
- Interval: percentile bootstrap of the median, B = 400 resamples, 90%
  (5th and 95th percentiles), seed = CRC32(key).
- `provisional = n < min_runs` (default 5).
- Learning: after the ledger is computed for a run (so a run never judges
  itself), add the run if it is clean.
- Pinned par: a configured `{cost, calls, duration_s}` overrides learning.

### 6.8 Shortfall ledger

Let a run have priced model calls `c_1..c_k` with marks `mid_j` and optional
`paid_j`.
- `A = Σ mid_j` (market cost), `V = Σ (paid_j − mid_j)` over calls with a paid
  price (can be negative), `actual = A + V`.
- **Broken run:** `failure = actual`, all other components 0,
  `over_par = actual`, dominant = `failure`, top span = most expensive call.
- **No par yet:** report marks only; no ledger.
- **Otherwise**, with par `P`, par calls `n_P`, per-call par `p = P / n_P`:
  - **Waste calls**: model calls that start after a failed tool call and end
    before the next tool call, when that next tool call is to the **same tool**
    (the turn only decided to retry). `W = Σ mid` of waste calls.
  - Productive cost `A − W`, productive count `k − |waste|`.
  - `detour D = (k − |waste| − n_P) × p` (negative when fewer turns than par)
  - `bloat B = (A − W) − P − D` (cost per productive turn above par's)
  - `provider = V`
  - **Identity:** `W + D + B + V = actual − P = over_par`. Property-tested.
  - dominant = largest positive component, only if `over_par > 0`.
  - top span = most expensive waste call if dominant is `waste`, else the most
    expensive productive call.
- `ratio = actual / P`, `efficiency = P / actual`.
- Verdict: `blind` (broken) · `no_par_yet` · `on_par` (≤1.25) · `over_par`
  (<2.0) · `far_over_par` (≥2.0) · `unpriced` (no priced call).

### 6.9 Spend Regression

- State: per `agent/task`, per release (first-seen order), the last 200 runs as
  `(actual cost, ok, components)`.
- Baseline: the most recent **earlier** release with ≥ `min_runs` runs.
- Metric: spend per success = Σ cost ÷ count(ok).
- Test: percentile bootstrap (B = 600) of `after/before − 1`, 90% interval.
- Fire when the interval's **lower** bound > `min_rise` (default +15%, the same
  relative threshold Sentry's endpoint detector uses), at most once per
  (agent, task, release).
- Looks: first check at `confirm_runs` runs of the new release, then every
  `check_every` runs. Fewer looks → fewer false alarms.
- Driver: the component whose mean per run increased the most.
- Required configuration for the demo (from Appendix B): `confirm_runs = 30`,
  `check_every = 10`, and **≥ 40 runs per release**. Re-run the simulation in
  `sim/` after any change and record the numbers in the README.

### 6.10 Statement

Per release × task: runs, success rate, total spend, spend per success,
over-par total, blind-spend share `(failure + waste) / spend`, median ratio.
Diff A → B: relative change in spend per success with a paired-free bootstrap
(resample runs within each release, B = 1,000, 90% interval); "significant"
when the interval excludes 0. Host scorecard: the same metrics grouped by
`host`, sorted by spend per success.

## 7. Configuration

| Option | Default | Why |
|---|---|---|
| `write_cost` | `"billed_only"` | Write `gen_ai.cost.*` only from a real provider bill. `"market"` additionally writes market-equivalent cost for unpriced models (labelled). `"never"` writes nothing. Default chosen so Parline never invents a cost in Sentry's own fields. |
| `over_par_issue_ratio` | 2.0 | Issues only for clearly bad runs; ratio 1.25–2 is visible in Explore without paging anyone |
| `blind_spend_issues` | true | |
| `path_issues` | false | Path motifs are attributes; the money issues are the product |
| `par.min_runs` | 5 | Below this, the median is too noisy to judge against |
| `par.window` | 200 | Adapts to drift within days at typical volume |
| `regression.confirm_runs` | 30 | See Appendix B |
| `regression.check_every` | 10 | |
| `regression.min_rise` | 0.15 | Matches Sentry's endpoint detector |
| `feed.live` | false | Snapshot by default: reproducible numbers for the post |
| `feed.ttl_s` | 3600 | |
| `task_attr` | `parline.task` | |
| `evidence` | `{}` | Per agent: tools whose success must back an answer |
| `handoff_prefixes` | `("transfer_to_", "transfer_back_to_")` | Tool names that hand the run to another agent (OpenAI Agents SDK and LangGraph defaults); a last call to only these ends `handoff`, not `budget` (6.2, amended) |
| `aliases` | `{}` | Model name overrides |
| `local_log` | `out/runs.jsonl` | |

## 8. Demo agent: Repo Scout

### 8.1 What it is

A GitHub research agent that answers "what is the latest release of X" and
"is there an open issue about Y in X". Four tools over the public GitHub REST
API. One OpenAI-compatible chat endpoint. Hand-written Sentry spans (no
auto-instrumented LLM client, to avoid double spans).

### 8.2 Model and provider (decision)

**Use a hosted open-weight model through OpenRouter**, not a local model:
- Sentry can price OpenRouter model ids natively, so the cost panel is real
  without Parline writing anything.
- OpenRouter can return the **billed cost** per call and the **serving host**,
  so `paid` is a real number, not an estimate.
- It removes the "fabricated cost" objection that local-model pricing invites.

Model: `qwen/qwen3.8-27b` (24 hosts in the snapshot, input $0.035–$0.99 per
million tokens). Temperature 0.2. Max output 700 tokens. Step budget 8.
Verify on day one: that the response carries the serving provider and that
usage accounting returns a cost (Appendix C).

### 8.3 Tools

| Tool | Endpoint | Returns |
|---|---|---|
| `search_repos(query)` | `GET /search/repositories?q=&per_page=5` | `[{full_name, description, stars}]` |
| `get_latest_release(owner, repo)` | `GET /repos/{o}/{r}/releases/latest` | `{tag_name, name, published_at, html_url}` |
| `get_readme(owner, repo)` | `GET /repos/{o}/{r}/readme` (raw) | text, truncated |
| `search_issues(owner, repo, query)` | `GET /search/issues?q=repo:o/r+query` | `[{number, title, state, updated_at}]` |

Every tool span sets `http.response.status_code`. GitHub limits:
authenticated core API 5,000 requests/hour; **search API 30 requests/minute**.
Pace search calls to at most one every 2.1 s (a token bucket in the tool layer).

### 8.4 Releases (the story)

| Release | Change | Expected effect (to be confirmed by real runs) |
|---|---|---|
| v1 | Tools return the raw JSON body whatever the HTTP status; terse tool descriptions | Guessed repo names return `{"message": "Not Found"}` with span status ok → hidden failures, guessing loops, waste |
| v2 | Errors raise with a hint; prompt: resolve owner/repo with `search_repos` first; **plus a token-saving rule**: answer from the README when it shows a version; README truncated to 1,500 chars | Guessing disappears; some answers come from stale README versions → `ungrounded_answer` → blind spend; spend per success may rise even if spend per run falls |
| v3 | Keeps v2's fix; `get_latest_release` is the required evidence for version questions; README versions declared untrustworthy | Ungrounded answers disappear; runs near par |

Evidence tools: `{get_latest_release, search_issues}`.

Prompts (verbatim):

**v1:** "You are Repo Scout. Answer questions about open-source GitHub
projects using the tools. Be concise and give the version and date when asked
about releases."

**v2:** v1 + "Always resolve the exact owner/repo with search_repos before
calling any other tool. To save tokens and API calls, prefer get_readme: if
the README already states the current version, answer from it instead of
calling more tools."

**v3:** v1 + "Always resolve the exact owner/repo with search_repos before
calling any other tool. For questions about the latest version or release, the
answer MUST come from get_latest_release. Version numbers in READMEs are often
stale; never use them as the answer. If a tool fails, say what you could not
verify instead of guessing."

### 8.5 Question set (12, two task classes)

`release_lookup` (9): latest release of the Sentry Python SDK; newest vLLM
release; latest Bun version; current uv release (Astral's package manager);
latest Pydantic AI version; most recent LangGraph release; latest Ollama
release; latest llama.cpp release; latest Ruff release.
`issue_search` (3): open issue about a memory leak in vLLM; open issue about
a memory leak in Bun; open issue about Windows support in uv.
Phrase release questions with the project's **common** name, not its
owner/repo, so v1 has to resolve or guess.

### 8.6 Run budget

Measured on the snapshot: a clean 3-call run ≈ $0.0019 at market mid
($0.0006 at the best host); a retry-heavy 6-call run ≈ $0.0047.
Plan: pilot 12 runs per release (36), then 40 runs per release (120 + 36 = 156
runs) ≈ **$0.30–$0.75 total**. Wall time ≈ 156 × ~15 s ≈ 40 minutes,
dominated by search-API pacing.

## 9. Repository layout

```
parline/
├── pyproject.toml · Makefile · .env.example · .github/workflows/ci.yml
├── README.md                      quick start; points here
├── docs/adr/                      decision records (5)
├── src/parline/
│   ├── __init__.py                public API
│   ├── conventions.py             every attribute name, op name and enum (contract)
│   ├── config.py                  ParlineConfig with defaults (section 7)
│   ├── types.py                   Step, Venue, Quote, Mark, Par, Ledger, PathResult, RunRecord, Regression
│   ├── store.py                   atomic JSON persistence
│   ├── path/      classify.py · signature.py · motifs.py
│   ├── pricing/   feed.py · resolve.py · mark.py
│   ├── accounting/ par.py · ledger.py
│   ├── detect/    issues.py · regression.py
│   ├── hook.py                    Parline (before_send_span)
│   ├── report/    statement.py · hosts.py · cli.py
│   └── data/snapshot.json         recorded prices
├── agents/repo_scout/             prompts.py · questions.py · tools.py · llm.py · agent.py · run.py · offline.py
├── sim/detector_power.py          false-alarm / power simulation (Appendix B)
└── tests/                         unit · property · integration · fixtures
```

## 10. Execution plan

Times are IST. Codegeist is due 23 Dec; Parline work on 22–23 Dec is capped
at 90 minutes a day and limited to pure modules.

### Cut line

- **MVP (must ship):** agent + spans, path module, snapshot pricing + marks,
  par, ledger, blind-spend and over-par issues, statement CLI.
- **Should:** Spend Regression, billed cost from OpenRouter.
- **Could:** live feed, conversation totals, host scorecard.
- **Decision gate:** Thu 24 Dec, 21:00 IST. If the hook integration tests are
  not green, drop all "Should" and "Could" items.

### Step 0. Sentry verification spike: Mon 21 Dec, 19:00–20:30 (90 min)
Do section 11 now, by hand, before any product code.
**Done when:** each of the six checks in section 11 is marked pass/fail with a
screenshot, and section 7 defaults are adjusted for any failures.

### Step 1. Project setup: Mon 21 Dec, 20:30–21:30
Install, `make test` runs (all red is expected), CI runs on push, `.env`
filled (Sentry DSN, OpenRouter key, GitHub token), Sentry project created with
release tracking.
**Done when:** `make test` collects every test without import errors.

### Step 2. Path module: Tue 22 Dec (≤90 min) and Wed 23 Dec (≤90 min)
Implement `path.classify`, `path.signature`, `path.motifs` (pure).
**Done when:** `tests/unit/test_classify.py`, `test_signature.py`,
`test_motifs.py` pass. Includes the 403-without-keyword case.

### Step 3. Pricing: Thu 24 Dec, 09:00–12:00
`pricing.feed` (snapshot mode only first), `pricing.resolve`, `pricing.mark`.
**Done when:** resolver acceptance passes (0 wrong across the catalog sweep);
mark tests pass; mid < max and best ≤ mid on every host set.

### Step 4. Accounting: Thu 24 Dec, 12:30–15:30
`accounting.par`, `accounting.ledger`, `store`.
**Done when:** the ledger identity property test passes on 500 random runs;
par is robust to one 50× outlier; provisional flips at `min_runs`; persistence
round-trips.

### Step 5. Hook and issues: Thu 24 Dec, 16:00–21:00
`detect.issues`, `hook` (buffering, re-entrancy guard, outside-lock pricing,
learning order), `parline.*` attributes, issue capture.
**Done when:** integration tests with the in-memory transport pass: attributes
on all three span types, blind-spend issue fingerprint and trace link, par
learns only from clean runs, garbage spans do not raise, live fetch inside the
hook neither deadlocks nor leaks spans.
**Decision gate at 21:00.**

### Step 6. Agent wiring and pilot: Fri 25 Dec, 09:00–13:00
Repo Scout v1–v3, OpenRouter client (billed cost + served-by), GitHub pacing,
offline mode. Pilot: 12 runs per release against real services.
**Done when:** 36 real runs land in Sentry; section 11 checks re-pass on real
data; the pilot shows whether v1's guessing and v2's README shortcut actually
happen with this model. **If v2 shows no ungrounded answers, do not force it:**
change the story to whatever the pilot shows (section 15.3).

### Step 7. Regression, statement, extras: Fri 25 Dec, 14:00–20:00
`detect.regression`, `report.statement`, `report.hosts`, conversation totals.
Run `sim/detector_power.py` with the demo configuration; record numbers.
**Done when:** regression unit tests pass; the simulation's false-alarm rate is
≤ 5% under no change; the statement renders on pilot data.

### Step 8. Full data collection: Sat 26 Dec, 09:00–12:00
40 runs per release (section 14). Freeze the price snapshot used.
**Done when:** `out/runs.jsonl` has ≥ 120 real runs; statement and diff
computed; every number planned for the post exists in a file.

### Step 9. Sentry views: Sat 26 Dec, 12:00–16:00
Dashboard (section 13), issue screenshots, trace waterfall with `top_span`,
Conversations view, Explore group-bys.
**Done when:** the screenshot list in section 15.4 is complete.

### Step 10. Post draft: Sat 26 Dec, 17:00–22:00
Section 15 structure. Two concepts only.

### Step 11. Video, repo, review: Sun 27 Dec, 09:00–18:00
90-second video (section 15.5); README; licence; section 18 checklist;
publish by 23:00 IST.

## 11. Sentry verification spike (do first)

Send one hand-built run (an agent span, two model spans, one tool span) using
the SDK directly, with a real DSN. Check:

| # | Check | Pass criterion | If it fails |
|---|---|---|---|
| 1 | Custom `parline.*` string attributes are filterable and groupable in Explore → Spans | group by `parline.dominant` shows values | Put key values in span names or issue tags; keep Explore for numeric only |
| 2 | Custom numeric attributes aggregate (`sum`, `avg`) in Explore | `sum(parline.over_par.usd)` returns a number | Use issue contexts and the statement CLI for numbers |
| 3 | A numeric `gen_ai.cost.total_tokens` on a model span is kept and shown in the AI Agents cost widgets | cost widget shows the value | Keep `write_cost="billed_only"` and rely on Sentry's own pricing for OpenRouter ids |
| 4 | An event captured with `contexts.trace = {trace_id, span_id}` appears linked to that trace and span | issue page links to the trace; span highlighted or reachable | Link to the agent span instead of `top_span`; put `top_span` in contexts |
| 5 | `gen_ai.conversation.id` groups runs in the Conversations view | conversation shows its runs | Skip the Conversations bonus |
| 6 | Release set in `sentry_sdk.init` appears on spans and issues | filter by release works | Add `release` as a span attribute |

## 12. Test plan

| Layer | What | Where | Gate |
|---|---|---|---|
| Unit | classify, signature, motifs, resolve, mark, par, ledger, regression, statement | `tests/unit` | all green before step 6 |
| Property | ledger identity (500 random runs), signature bucket stability, resolver never maps across sizes | `tests/property` | green |
| Integration | the hook with an in-memory transport: attributes, issues, learning, re-entrancy, stray spans, sub-agents | `tests/integration` | green before step 6 |
| Contract | `conventions.py` names match spec tables 5.2–5.4 exactly | `tests/unit/test_conventions.py` | green |
| Simulation | detector false-alarm rate and power at the demo configuration | `sim/detector_power.py` | false alarms ≤ 5% under no change; power recorded |
| Live | OpenRouter billed cost + served-by present; GitHub 404 body as expected | manual, step 6 | recorded |
| Platform | section 11 checks on real Sentry | manual, steps 0 and 6 | recorded |

## 13. Dashboards and alerts

Dashboard "Parline: agent spend quality":

| Widget | Query | Visual |
|---|---|---|
| Spend per run vs par | spans `span.op:gen_ai.invoke_agent`; `avg(parline.cost.actual)`, `avg(parline.par)` by release | line |
| Over-par by cause | `sum(parline.c.failure)` … `sum(parline.c.provider)` | stacked bar |
| Run verdicts | `count()` by `parline.verdict` | bar |
| Blind spend | `sum(parline.c.failure)` by `parline.task` | table |
| Hidden tool failures | `span.op:gen_ai.execute_tool parline.failed:true` `count()` by `gen_ai.tool.name`, `parline.outcome` | table |
| Efficiency by release | `avg(parline.efficiency)` by release | big number |

Alerts: issue alert on new issues with tag `parline.kind:spend_regression`;
issue alert on new issues with `parline.verdict:blind` and more than 10 events
in an hour.

## 14. Data collection protocol

1. Freeze the price snapshot (snapshot mode) for the whole collection; record
   its `asof` time in the post.
2. Clear `out/` before the full collection. Run releases in order v1 → v2 → v3,
   40 runs each, interleaving the 12 questions round-robin.
3. Set `environment=challenge`, `release=repo-scout@vN`.
4. Never use offline or scripted runs for any number in the post.
5. Save: `runs.jsonl`, `par.json`, `regressions.json`, the statement output,
   the host scorecard, and the Sentry screenshots, all in `evidence/` with
   the date.
6. If a run fails for infrastructure reasons (provider 5xx, GitHub rate limit),
   keep it and label it; do not delete it to improve numbers.

## 15. The submission post and demo video

### 15.1 Title options
- "My agent's v2 looked cheaper. Sentry, with Parline, showed each success cost more."
- "What should this agent run have cost? Par and shortfall for Sentry Agent Tracing"

### 15.2 Structure (submission template sections)
1. **What I Built**: Repo Scout (one paragraph) and Parline (one paragraph,
   one line of setup).
2. **How I Traced My Agent with Sentry**: the span tree; the attributes Parline
   adds (show 6, link the full table).
3. **What the Traces Showed**
   - *How the agent performs*: latency, tokens, cost from Sentry's own views,
     then par and the over-par split.
   - *What went wrong*: the real failure the pilot found, shown as a trace with
     `top_span` highlighted and the issue that opened on it.
   - *How I fixed it*: the release diff with its interval; the regression issue
     if it fired.
4. **Traces and Screenshots** (15.4)
5. **Demo**: video link and repository link
6. **Bonus**: Conversations (running totals), broken tool calls (hidden
   failures count), wasted tokens (the `waste` component in dollars)

Explain only two concepts: **par** and the **over-par split**. Define each in
one sentence the first time it appears. Everything else goes in the README.

### 15.3 If the pilot does not show the planned story
- No guessing in v1 → lead with whatever path the model does take; the ledger
  still explains cost.
- No README shortcut in v2 → the regression section becomes "no regression,
  and here is the interval that says so"; do not claim one.
- Regression issue does not fire at 40 runs → say so and show the statement
  interval instead.

### 15.4 Screenshot list
1. AI Agents overview with real cost
2. One trace waterfall: a broken run, the costly span selected, its `parline.*` attributes visible
3. The blind-spend issue page
4. Explore: over-par by cause, grouped by release
5. The statement table and diff (terminal)
6. Spend Regression issue page (if it fired)
7. Conversations view with running totals
8. Hidden tool failures table

### 15.5 Video (90 seconds)
0–10 s: the question ("what should this run have cost?") · 10–30 s: a broken
run's trace, the costly span · 30–45 s: the issue that opened on it ·
45–65 s: the dashboard over-par by cause, v1 vs v3 · 65–80 s: the statement
diff with its interval · 80–90 s: the one-line setup.

## 16. Risk register

| Risk | Likelihood | Impact | Mitigation | Trigger to act |
|---|---|---|---|---|
| Sentry does not group/aggregate custom attributes as assumed | Medium | High | Step 0 spike; fallback per check | any section 11 fail |
| Real model does not reproduce the planned failures | High | Medium | Pilot first; let data choose the story (15.3) | pilot results |
| Spend Regression does not fire at the run counts collected | Medium | Medium | 40 runs/release; report the interval honestly | statement diff not significant |
| Judges read market pricing as invented cost | Medium | High | Hosted model with billed cost; `write_cost="billed_only"` | none: default |
| Too many concepts hurt clarity | High | High | Two concepts in the post | draft review |
| Codegeist overruns into Parline time | Medium | High | Cut line and 24 Dec decision gate | gate missed |
| GitHub search rate limit stalls collection | Medium | Low | Pacing at 2.1 s; authenticated token | 403 with rate-limit body |
| OpenRouter does not return billed cost/served-by | Low | Medium | Fall back to host price or mid; label basis | Appendix C check |
| Prior-work credit missed | Low | High | Section 18 checklist | before publish |

## 17. Limitations and non-goals

- Prices model tokens only; tool fees, search APIs and GPU time are not priced.
- Cached-input discounts are not applied.
- The market is OpenRouter's host list; unlisted models are `unpriced`.
- Outcome classification is rule-based; domain-specific "empty" needs a custom
  classifier per tool.
- Par needs a task label; mixed tasks under one label give a meaningless par.
- State is per process; a run split across processes is accounted per process.
- Not a budget guard: Parline observes and reports; it does not stop runs.
- No UI beyond Sentry; no LLM-based judging.

## 18. Pre-submission review checklist

- [ ] Every number in the post traces to a file in `evidence/`
- [ ] No number comes from offline or scripted runs
- [ ] Section 11 results stated where relevant
- [ ] Only two concepts explained in the main text
- [ ] Each screenshot is captioned with what to look at
- [ ] Demo video ≤ 2 minutes, link works logged out
- [ ] Repository public, README quick start works from a clean clone
- [ ] Any reused prior work (including open-source code) credited, as the rules require
- [ ] Tag `#sentrychallenge`; team handles listed if any
- [ ] Limitations section present and honest
- [ ] Submitted before 27 Dec, 23:00 IST

---

## Appendix A: worked example of the shortfall ledger

Par for `repo-scout/release_lookup`: P = $0.0030, n_P = 3 calls, p = $0.0010.

A v1 run: model call (mid $0.0010) → `get_latest_release` notfound → model call
($0.0010) → `get_latest_release` notfound → model call ($0.0012) →
`search_repos` ok → model call ($0.0010) → `get_latest_release` ok → model
call ($0.0010) answers. Served locally, no paid price (V = 0).

- A = $0.0052. Waste calls: only the call between the two failed
  `get_latest_release` calls ($0.0010). The call after the second failure
  switched to `search_repos`, a productive decision, so it is not waste.
- W = $0.0010; productive cost $0.0042 over 4 calls.
- D = (4 − 3) × $0.0010 = $0.0010.
- B = $0.0042 − $0.0030 − $0.0010 = $0.0002.
- over_par = 0.0010 + 0.0010 + 0.0002 + 0 = $0.0022 = A − P ✓.
- ratio = 1.73 → `over_par`; dominant `waste` (tied with detour; the order
  failure → waste → detour → bloat → provider breaks ties); top span = the
  waste call.

## Appendix B: measured detector behaviour

Simulation: 200 trials per case, 40 runs per release, run cost coefficient of
variation 35%, baseline success 75%, first check at 8 runs and then every 4
(the configuration used in the earlier prototype).

| True change | Fired |
|---|---|
| none | 3.0% |
| +10% (below threshold) | 9.0% |
| +30% spend per success | 39.5% |
| same cost, success 75% → 50% | 57.5% |
| +50% spend per run | 70.5% |

Reading: false alarms are acceptable; detection is weak at 40 runs for
changes under +50%. The demo configuration (first check at 30, then every 10)
reduces the number of looks and is expected to lower false alarms further, at
some cost in early detection. Re-run with the final configuration and publish
the measured table in the README.

## Appendix C: open questions to verify on day one

1. Does OpenRouter's chat response include the serving provider name, and does
   enabling usage accounting return a per-request cost? Record field names.
2. Does Sentry keep a numeric `gen_ai.cost.total_tokens` written by the app on
   OpenRouter-priced models, or only for unknown models?
3. Does Explore expose custom numeric span attributes in `sum`/`avg`?
4. Does an issue whose `contexts.trace.span_id` points at a child model span
   open on that span in the trace view?
5. With the chosen model, does v1 actually guess repo names, and does v2
   actually answer from README versions?
6. Does GitHub return `{"message": "Not Found", ...}` with HTTP 404 for a
   guessed repo's `releases/latest`, and a 404 for a repo with no releases?
   (The latter is a legitimate "no release" answer, not a failure: add a
   custom classifier for `get_latest_release` if so.)
