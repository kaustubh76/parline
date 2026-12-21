# ADR-0003: No LLM judge anywhere in the pipeline

Status: accepted · Date: 2026-12-21

## Context
Deciding whether a run "succeeded" could use a model to grade the answer.

## Decision
Every verdict is a deterministic rule over span data: HTTP status, error
bodies, empty results, terminal outcome, evidence tools. No model calls.

## Consequences
+ Same spans → same verdict, every time; tests are exact.
+ Zero added cost and latency in the host process; nothing to price for Parline itself.
+ Every verdict can be explained by pointing at a span.
− Cannot judge answer quality. A grounded but wrong answer counts as success.
  The `evidence` config (tools whose success must back an answer) narrows the
  gap for the cases that matter most (e.g. version answers must come from
  `get_latest_release`).
− Custom classifiers per tool are the escape hatch for domain rules.
