# Parline

**What should this agent run have cost, and where did the rest go?**

Parline is a `before_send_span` hook for Sentry Agent Tracing. For every agent
run it adds:

- **market marks** on each model call: what those exact tokens cost at the
  median host, at the best host, and what you actually paid;
- **par**: what a clean run of this agent on this task costs, learned from its
  own healthy runs, with a 90% interval;
- **a shortfall ledger** that splits `actual − par` exactly into failure, waste,
  detour, bloat and provider;
- **a path verdict**: what the run did, with failures Sentry marks as ok
  (a tool that returned `{"message": "Not Found"}` with status 200);
- **issues**: Blind spend, Over par, and a per-release **Spend Regression**.

```python
import sentry_sdk
from parline import Parline

sentry_sdk.init(dsn=..., traces_sample_rate=1.0, before_send_span=Parline())
```

> **This is a skeleton.** Contracts (`conventions.py`, `config.py`, `types.py`),
> the agent's prompts and questions, the test fixtures and the full test suite are
> written. Everything else raises `NotImplementedError` with a docstring that says
> exactly what to build and which spec section defines it. The full build plan is
> [`docs/PARLINE_BUILD_SPEC.md`](docs/PARLINE_BUILD_SPEC.md).

## State of the skeleton

| | Count | State |
|---|---|---|
| Contract tests (`tests/unit/test_conventions.py`) | 6 | **pass** now; must keep passing |
| Unit tests | 140 | red: `NotImplementedError` only |
| Property tests (seeded, 3 × 500 cases) | 1,500 | red: `NotImplementedError` only |
| Integration tests (real `sentry_sdk` 3.1, in-memory transport) | 13 | red: `NotImplementedError` only |

Every red test fails with `NotImplementedError` and nothing else (checked).
A test that fails any other way is a bug in the skeleton: fix the test first.

## Build order (each step ends with its tests green)

| Step | Module(s) | Tests that go green | Spec |
|---|---|---|---|
| 0 | none (Sentry spike) | `integration::test_sdk_delivers_children_first_and_keeps_edits` is the check, once the hook exists | 11 |
| 1 | `store.py` | `test_store_and_report::test_store_*`, `test_append_jsonl`, `test_corrupt_*` | 4.5 |
| 2 | `path/classify.py` | `test_classify.py` (69) | 6.1–6.2 |
| 2 | `path/signature.py`, `path/motifs.py` | `test_path.py` (20), property: signature + verdict (1,000) | 6.3–6.4 |
| 3 | `pricing/feed.py`, `resolve.py`, `mark.py` | `test_pricing.py` (20) | 5.7, 6.5–6.6 |
| 4 | `accounting/par.py`, `ledger.py` | `test_accounting.py` (16), property: ledger identity (500) | 6.7–6.8 |
| 5 | `detect/issues.py`, `hook.py` | `test_detect.py` issue contracts, `integration/test_hook.py` (13) | 4.2–4.4, 5 |
| 6 | `agents/repo_scout/*` | `make offline` runs clean; then `make pilot` | 8 |
| 7 | `detect/regression.py`, `report/*`, `sim/` | `test_detect.py` watch tests, `test_cli_gate_exit_code`, `make sim` | 6.9–6.10, App. B |

Cut line (spec 10): if Thursday 24 Dec 21:00 IST arrives with step 5 red,
drop the regression detector and ship path + ledger + issues.

## Layout

```
src/parline/
  conventions.py   every attribute/op name and vocabulary         COMPLETE
  config.py        ParlineConfig, defaults from spec section 7    COMPLETE
  types.py         Step, Venue, Quote, Match, Mark, PathResult,
                   Par, Ledger, Regression, RunRecord             COMPLETE
  store.py         atomic JSON / JSONL persistence
  path/            classify · signature · motifs
  pricing/         feed · resolve · mark
  accounting/      par · ledger
  detect/          issues · regression
  hook.py          Parline (before_send_span)
  report/          statement · hosts · cli
  data/snapshot.json   real OpenRouter prices, 2026-12-20T11:06:43Z
agents/repo_scout/ prompts.py + questions.py COMPLETE; tools · llm · agent · run · offline
sim/               detector_power.py
tests/             conftest.py COMPLETE (span builders, Steps, CaptureTransport)
                   unit · property · integration · fixtures
tools/             make_fixture_runs.py (regenerates the synthetic statement fixture)
docs/              PARLINE_BUILD_SPEC.md · adr/0001–0005
```

## Commands

```
make setup        install with dev tools
make test         everything
make unit | property | integration
make lint typecheck
make offline      scripted model + fake GitHub, nothing leaves the machine
make pilot        real services, 12 runs per release
make collect      40 runs per release (the data in the post)
make statement    v1 → v3 release statement from out/runs.jsonl
make sim          detector false-alarm / power table
```

## Rules for whoever builds this

1. Never write an attribute name as a string outside `conventions.py`.
2. The hook never raises, never blocks on the network, never holds its lock
   across pricing or `capture_event`.
3. Every number shown to a user comes with its sample size; every % change with its interval.
4. Numbers in the write-up come from `make collect` with the bundled snapshot,
   never from `make offline` or the synthetic fixtures.
5. Do not tune detector thresholds on the demo agent's data (ADR-0005).

## Detector behaviour

Fill in from `make sim` with the final configuration before submission.
Prototype configuration (first look at 8 runs, then every 4; 40 runs per release):
false alarms 3.0%, +50% per run detected 70.5% of the time. See spec Appendix B.

## Prior work and credits

Built for the DEV × Sentry Agent Tracing Challenge (Dec 2026). The challenge
rules ask entrants to credit non-trivial prior work: list here any earlier
project of yours whose ideas or code this reuses, plus OpenRouter (price data)
and the Sentry Python SDK.
