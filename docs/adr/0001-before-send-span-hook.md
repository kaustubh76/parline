# ADR-0001: Integrate through `before_send_span`, not a wrapper SDK or a backend service

Status: accepted · Date: 2026-12-21

## Context
Parline must judge a whole agent run (path, par, ledger) and write the result
onto the run's agent span, so it shows up in Sentry's own trace view, Explore
and dashboards. Options:

1. A wrapper around the LLM client and tools (like most agent observability SDKs).
2. A backend service reading spans from Sentry's API after ingestion.
3. The SDK's `before_send_span` callback.

## Decision
Option 3. In SDK 3.x spans are streamed as they end, children before parents,
and `before_send_span` may edit each span. When the agent span arrives, every
model and tool span of the run has already passed through the hook, so the
run can be judged and the verdict written onto the agent span before it leaves.

## Consequences
+ One line of setup; works with any instrumentation that emits `gen_ai.*` spans.
+ Results live in Sentry's data model (attributes, issues), not in a side UI.
+ No extra service, no API polling, no ingestion delay.
− Runs in the host process: must never raise, block, or leak (see spec 4.4).
− Cannot drop spans and cannot see spans the SDK sampled out. A sampled-out
  trace is a missing run, not a wrong one; document sample-rate effects.
− A trace whose agent span is never sent (crash before end) is evicted unjudged.
− Cross-process runs (agent calls a backend) are judged only on spans from this process.

## Verified
Spec section 11, checks 1–2, and `tests/integration/test_hook.py::test_sdk_delivers_children_first_and_keeps_edits`
on sentry-sdk 3.1.0: delivery order chat, tool, chat, agent; edits on the agent span persist to the envelope;
`capture_event` from inside the hook is delivered.

Contract probe, 2026-12-21, sentry-sdk 3.1.0 on CPython 3.12 with an in-memory transport
(read from `client._capture_telemetry`, `traces.Span` and `utils.format_attribute`, then confirmed at runtime):

| Question | Finding | Consequence for the hook |
|---|---|---|
| Shape of the dict passed in | `{trace_id, span_id, parent_span_id?, name, status, is_segment, start_timestamp, end_timestamp, attributes}`; attribute values are **raw** (typed `{value, type}` only in the envelope) | Read and write plain values |
| Status vocabulary | `ok` / `error` only | Anything other than `ok`/`unset`/missing counts as failed |
| What survives the hook | Only `name` and `attributes` are copied back; **a status edit is discarded**. If the callback raises, the SDK restores the original span | Parline never rewrites status (it couldn't anyway) |
| Attribute values | Re-applied through `format_attribute`: `None` turns into the string `"None"`, `inf`/`nan` into strings, dicts into `repr` | Never write `None` or non-finite floats; drop them before writing |
| Scope data | `sentry.release`, `sentry.environment` and `gen_ai.conversation.id` are applied to every span **before** the callback | Read release and environment from the span; fall back to client options |
| Re-entrancy | A span started and ended inside the callback calls the callback again, **synchronously, on the same thread** | A thread-local busy flag is required, not optional |
| Issue linking | `capture_event` called inside the callback keeps an explicit `contexts.trace = {trace_id, span_id}` unchanged | Issues can open on a child span (`top_span`) |
| `sentry_sdk.new_trace()` | Exists in 3.x (a plain call that resets the propagation context) | One trace per run in the demo agent |

Platform checks that need a real project (Explore grouping and aggregation, cost widgets,
Conversations, issue → span navigation) come from `tools/sentry_spike.py`, recorded in
`evidence/spike-<date>.md`.

Platform checks on sentry.io, 2026-12-21 (spec section 11; project `acr-rm/parline`, read back
through the Sentry API with the `sentry` CLI 4.9.0):

| # | Check | Result |
|---|---|---|
| 1 | Custom string attributes group in Explore | pass: group by `parline.dominant` returns `waste` |
| 2 | Custom numeric attributes aggregate | pass, **typed form only**: `sum(tags[parline.over_par.usd,number])` = 0.0022; the bare `sum(parline.over_par.usd)` is rejected as a string field |
| 3 | An app-written `gen_ai.cost.total_tokens` is kept for a model Sentry cannot price | pass: 0.0014 on `spike-local-27b` |
| 4 | `contexts.trace = {trace_id, span_id}` links an issue to a child span | pass: the event keeps the child chat span's id |
| 5 | `gen_ai.conversation.id` groups runs in Conversations | pass; its tool-error count read 0 for a tool that returned a 404 body |
| 6 | The release reaches spans and issues | pass |

Consequence: every Explore query, dashboard widget and alert on a numeric `parline.*`
attribute is written as `tags[<name>,number]` (README, `tools/sentry_dashboard.py`).

End to end on sentry.io, 2026-12-22 (project `acr-rm/parline-wiring`): 160 scripted Repo
Scout runs went through the real hook and SDK transport. Then `tools/sentry_check.py`
compared what Sentry stored with the run log: 35/35 checks pass. Run counts and money sums
match to 1e-9, and so do hidden tool failures, issue events and conversations. Each issue
kind opens where spec 5.5 says: blind and over-par issues on the run's `top_span` (a
`gen_ai.chat` span), a Spend Regression issue on the `gen_ai.invoke_agent` span that ran
the check. The same check on real model and GitHub data is the pilot's job (spec step 6).

SDK side effect found on the way: the httpx integration sends `sentry-trace` and `baggage` to
every outgoing request by default. The demo agent sets `trace_propagation_targets=[]`, so
third-party APIs (GitHub, the model provider) don't receive our release, environment or DSN
key.
