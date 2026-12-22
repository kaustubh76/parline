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

## The escape hatch in use (2026-12-22)
GitHub's `GET /repos/{o}/{n}/releases/latest` returns the same 404 body
(`{"message": "Not Found", "status": "404"}`) for a repository that does not exist and
for one that exists but has never published a release. That was checked against
`octocat/Hello-World` (spec Appendix C question 6). The generic rules can only call both
`notfound`, so a correct "it has no releases" answer would count as blind spend.

The demo's tool (v2, v3) makes one `GET /repos/{o}/{n}` after such a 404 and, if the repo
exists, returns `{"no_release": true, ...}`. `agents/repo_scout/classifiers.py` classifies
exactly that result as `ok` (rule 1, before the HTTP-status rule) and leaves everything else
to the generic rules. The span keeps the release call's own status (404), so the decision
stays explainable from the span. v1 still returns GitHub's raw body and stays `notfound`.
Still deterministic, with no model involved.
