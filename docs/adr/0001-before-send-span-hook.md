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
