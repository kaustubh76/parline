# Parline

**What should this agent run have cost, and where did the rest go?**

Sentry Agent Tracing shows what an agent run cost. Parline adds what it *should* have
cost and which span the rest of the money went to. It is a `before_send_span` hook for
the Sentry Python SDK 3.x: no server, no database, no extra service, one line to enable.

```python
import sentry_sdk
from parline import Parline

sentry_sdk.init(dsn=..., release="my-agent@1.4.0", traces_sample_rate=1.0,
                before_send_span=Parline())
```

Then label each run with its task class so par compares like with like:

```python
with sentry_sdk.start_span(name="invoke_agent scout", attributes={
        "sentry.op": "gen_ai.invoke_agent", "gen_ai.agent.name": "scout",
        "parline.task": "release_lookup"}):
    ...
```

For every agent run Parline adds:

- **market marks** on each model call: what those exact tokens cost at the median host,
  at the cheapest host, and what you actually paid (billed, or the serving host's price);
- **par**: what a clean run of this agent on this task costs, learned from its own healthy
  runs, with a 90% bootstrap interval;
- **a shortfall ledger** that splits `actual − par` *exactly* into `failure`, `waste`,
  `detour`, `bloat` and `provider`, and names the span carrying most of the excess;
- **a path verdict**: what the run did, including failures Sentry records as successes
  (a tool that returned `{"message": "Not Found"}` with span status ok);
- **issues**: *Blind spend* (a failed run that spent money), *Over par* (≥ 2× a firm par),
  and a per-release **Spend Regression** on spend per *successful* run.

Everything is deterministic: no LLM judge (ADR-0003), and every number can be recomputed
from the spans and the dated price snapshot. The full design is
[`docs/PARLINE_BUILD_SPEC.md`](docs/PARLINE_BUILD_SPEC.md); decisions are in
[`docs/adr/`](docs/adr/).

## With Sentry's AI integrations

An agent already instrumented by one of Sentry's integrations needs only the hook, plus a
task label:

```python
import sentry_sdk
from sentry_sdk.integrations.openai_agents import OpenAIAgentsIntegration
from agents import Runner                    # the OpenAI Agents SDK
from parline import Parline

sentry_sdk.init(dsn=..., traces_sample_rate=1.0, before_send_span=Parline(),
                integrations=[OpenAIAgentsIntegration()])

sentry_sdk.set_attribute("parline.task", "release_lookup")  # reaches every span in scope
result = await Runner.run(agent, question)
```

Two integrations were run end to end through the hook, offline, on sentry-sdk 3.1.0. The
plain OpenAI integration is in the test suite
([`tests/integration/test_openai_integration.py`](tests/integration/test_openai_integration.py)).
The OpenAI Agents SDK runs are pinned in the tests by the exact values the integration wrote.

The Agents SDK path was also run live (2026-12-26, parline installed from GitHub, openai-agents
0.30). [`tools/integration_check.py`](tools/integration_check.py) sends a real model (OpenRouter)
through the integration and Parline to a separate Sentry project. It then reads the spans and
issues back and checks them against what the hook concluded. All 27 checks passed:
- a 404 body behind a span marked ok was read as a hidden failure, and its run as blind spend,
  with the issue;
- a triage agent's handoff ended `=>handoff`, not as a failure;
- the market cost on every model span in Sentry matched the hook's to the 9th decimal;
- no billed cost arrived (#8497).
It refuses to send anywhere but the wiring project.

| | OpenAI integration (openai 3.76) | OpenAI Agents SDK integration (0.30) |
|---|---|---|
| model calls priced at the market (`parline.cost.mid`, `.best`) | yes | yes |
| tool outcomes, including a 404 body with span status ok | yes (your tool spans) | yes |
| how the run ended: `answer`, `budget`, `silent`, `handoff` | yes | yes |
| par, the shortfall ledger, and the three kinds of issue | yes (your agent span) | yes |
| what you actually paid (`parline.cost.paid`) and which host served the call | no | no |

**What you actually paid.** Neither integration keeps OpenRouter's billed `usage.cost` or
its `provider` field (the host that served the call), so with them Parline reports the
market price only.
[getsentry/sentry-python#8497](https://github.com/getsentry/sentry-python/issues/8497) asks
for both. Apps that create their own model spans can set `parline.billed_usd` and
`parline.served_by`, as Repo Scout (the agent Parline is measured on) does.

**Handoffs.** Each agent's part of a handoff is its own run. A router whose last call is a
handoff tool (`transfer_to_*`, configurable as `handoff_prefixes`) ends `=>handoff` rather
than "ran out of steps", and learns its own par.

**Other integrations.** LangChain, LiteLLM and Google GenAI write the reply to the same
attributes as OpenAI. Anthropic and Pydantic AI write `gen_ai.output.messages`, which
Parline has always read. Both were checked against the SDK's source, not run end to end.

## Quick start

```bash
python3 -m venv .venv && . .venv/bin/activate     # Python 3.10+
make setup                                         # editable install + dev tools
make test                                          # 2,556 tests, no network
make offline                                       # Repo Scout, scripted model + fake GitHub
python -m parline.report.cli statement --jsonl out/offline/runs.jsonl \
       --from repo-scout@v1 --to repo-scout@v3     # synthetic numbers: wiring check only
```

With real services (`cp .env.example .env` and fill in `SENTRY_DSN`, `LLM_API_KEY`,
`GITHUB_TOKEN`):

```bash
python tools/sentry_spike.py   # once: verify Sentry stores/queries parline.* (spec §11)
make preflight                 # read-only check of keys, GitHub, model credit or free calls, Sentry: fix every FAIL
make pilot                     # 12 runs per release; environment "pilot", state in out/pilot (PILOT=…)
make collect                   # 40 runs per release; environment "challenge": the write-up's data
make collect RUNS=5            # on a free model: what a day's free calls allow ...
make collect RUNS=5 RESUME=1   # ... and the next day, each release where it stopped
make statement hosts           # add OUT=out/pilot for the pilot's numbers
make evidence TAG=collection   # run log, state and reports → evidence/collection-<date>/
make numbers DIR=evidence/collection-<date>   # every number the post needs, its source, the story check
```

## What lands in Sentry

| Span | Attributes (full table: spec §5.2–5.4) |
|---|---|
| model (`gen_ai.chat`) | `parline.priced`, `parline.model_id`, `parline.match`, `parline.cost.mid`, `parline.cost.best`, `parline.best_host`(`.quantization`), `parline.cost.paid`(`_basis`), `parline.host`, `parline.provider_gap`, `parline.mark.asof`, `parline.hosts` |
| tool (`gen_ai.execute_tool`) | `parline.outcome` (`ok`, `empty`, `notfound`, `ratelimit`, `denied`, `invalid`, `timeout`, `error`), `parline.failed` |
| agent (`gen_ai.invoke_agent`) | `parline.verdict`, `parline.cost.actual`, `parline.par`(`.lo`/`.hi`/`.n`/`.provisional`), `parline.over_par.usd`, `parline.c.{failure,waste,detour,bloat,provider}`, `parline.dominant`, `parline.top_span`, `parline.ratio`, `parline.efficiency`, `parline.path.*`, `parline.hidden_tool_failures`, `parline.conversation.*` |

Explore → Spans, `span.op:gen_ai.invoke_agent`: `sum(tags[parline.over_par.usd,number])`
grouped by `parline.dominant`; `avg(tags[parline.efficiency,number])` grouped by `release`;
`count()` grouped by `parline.verdict`. Issues: `logger:parline`.

Numeric `parline.*` attributes must be referenced in the typed form `tags[<name>,number]`
in Explore, dashboards and alerts: Sentry reads a bare custom name as a string and rejects
`sum()` on it (verified on sentry.io, ADR-0001). Sentry's own `gen_ai.*` fields need no
prefix.

**Sentry's own cost fields are left alone by default** (`write_cost="billed_only"`,
ADR-0004): `gen_ai.cost.*` is written only from a real provider bill. `write_cost="market"`
also fills them with the labelled market-equivalent price for models Sentry cannot price
(local, renamed, self-hosted). `"never"` writes nothing.

## Sentry setup

Everything on the Sentry side is scripted (`tools/`, using the authenticated `sentry` CLI):

```bash
python tools/sentry_spike.py                                        # once: spec §11 platform checks
python tools/sentry_dashboard.py validate --project ORG/PROJECT     # every widget query, through Explore
python tools/sentry_dashboard.py create   --project ORG/PROJECT --environment challenge   # 9 widgets
python tools/sentry_alerts.py --project ORG/PROJECT --env challenge # Spend Regression + blind-spend burst
python tools/sentry_alerts.py --project ORG/PROJECT --status        # trigger, filters, last fired
python tools/sentry_check.py  --project ORG/PROJECT --env challenge --log out/runs.jsonl
```

`sentry_check.py` reconciles Sentry with the local run log for the log's time window:
- agent spans per release and verdict;
- cost and shortfall sums per release, to 1e-9;
- hidden tool failures;
- blind-spend, over-par and Spend Regression issue events;
- conversations;
- trace links (spec 5.5), read from an event of the checked environment: blind and over-par
  issues open on the run's `top_span` (a model span), and a Spend Regression issue opens on
  the agent span that ran the check.

It also records one observation that never fails the check (spec §11 check 3, Appendix C
question 2): per release, Sentry's own `gen_ai.cost.total_tokens` on model spans next to the
provider's bill (`parline.cost.paid` where the basis is `billed`). That shows whether Sentry
keeps the billed cost Parline writes or prices the call itself. On unbilled runs of
`qwen/qwen3.8-27b` in the wiring project (scripted runs, 2026-12-24), Sentry's estimate was
2.27× Parline's market mid in every release; the collection's own check replaces this figure.

It writes `evidence/sentry-check-<env>-<date>.{json,md}`.

**Dashboards** are saved with an environment filter (`--environment`), so the spike and the
pilot never show up as extra release series. **Alerts** are scoped by an `environment` tag
filter, so test traffic never pages anyone. Both scripts are idempotent.

The burst alert has no trigger on purpose. A rule without one checks its filters on every
event, which is what an "events in an hour" filter needs. This was tested: a twin rule in the
wiring project (`--to-me`, which emails only the signed-in user) fired 10 s after a 40-run
burst. The API showed `lastTriggered` about 5 minutes later. The twin rules are now disabled.

**Pilot and collection are kept apart.** `make pilot` runs in environment `pilot` with its
state in `out/pilot/`. The collection (`make collect`) runs in `challenge` with `out/`, so its
par, its regressions and the dashboard start clean (spec §14). Both targets refuse a folder
that already holds a `runs.jsonl` before anything starts. The runner itself refuses a release
already in its log unless `--append`, but appending to an earlier pilot would judge the new
runs against its par and regression baseline. Pass a fresh folder instead
(`make pilot PILOT=out/pilot-2`, `make collect COLLECT=…`); `make preflight` checks the same
folders. `tools/sentry_check.py --log <folder>/runs.jsonl` checks only that log's own time
window, so earlier runs in the same environment don't count.
`make evidence OUT=… TAG=…` copies a run's log, state, statement and host scorecard to
`evidence/<TAG>-<date>/`.

Sentry groups Parline's issues by agent, task and cause, not by environment, so the
collection's events would join an issue the pilot opened, and the write-up's issue screenshots
would mix the two. `make preflight` names every Parline issue already in the project (a WARN).
Delete them before `make collect`, in Sentry or with
`sentry api --method DELETE /api/0/organizations/<org>/issues/<id>/`.

The agent sends no `sentry-trace` or `baggage` headers to GitHub or the model provider
(`trace_propagation_targets=[]`). Their requests still appear as `http.client` spans.

A request whose connection never opened is repeated (up to 5 attempts, connect timeout 4 s)
by both clients. Such a request never reached GitHub or the model provider, so it isn't the
agent's failure and can't be billed twice. Read timeouts and HTTP errors are never repeated,
except a model's HTTP 429 (below).
Each repeat is counted on the span (`repo_scout.connect_retries`), and every collection ends
with `network: N connection retries (GitHub), M (model)` (spec 14.6). This was needed: on
2026-12-22, 20–30% of connections from the collection machine to `api.github.com` never
opened.

A refusal on the account's side (HTTP 401, 402 or 403 from the model provider: a bad key, or
no credit) stops the collection at the first run it hits, because every later run would fail
the same way and be logged as the agent's crash. `make preflight` reads the OpenRouter
account's credit (bought minus used). A key's spending limit is not money.

**The collection runs on a free model.** `LLM_MODEL=nvidia/nemotron-3.5-lightning:free`:
OpenRouter's free endpoint of a model that 5 paid hosts also serve. A free call bills $0, and
Parline takes a $0 bill as no price at all (`pricing/mark.py`): counted as paid, it would make
every free run cost $0 and put no release over par. Each call is judged at the market of the
paid model of the same name instead (`pricing/resolve.py` drops the `:free`), priced from the
bundled snapshot as every collection run is (spec 14.1). For this model that is OpenRouter's
catalog price, one venue labelled `catalog`. 5 paid hosts serve it live, and `PRICES=live`
would use them, but live prices can't be reproduced and `make numbers` refuses them. So
`parline.cost.actual` is the market cost, `parline.cost.paid` is absent, and the $0 the agent
reported stays on the span as `parline.billed_usd`. Free models are limited instead of billed,
and the runner keeps the limits out of the measurements:

- calls are spaced 3.1 s apart (free models allow 20 a minute);
- an HTTP 429 is waited out (`Retry-After`, else 5, 10, 20, 40 and 60 s) and the call
  repeated. A 429 never reached a model, so it can't be billed or change what the agent did.
  Each wait is counted on the span (`repo_scout.refusals_waited`). If the refusals outlast the
  waits, the collection stops (exit 75) with the command to resume;
- before every run it reads the day's free calls left (`GET /key`) and stops (exit 75) when
  fewer are left than one run can make (`--max-steps`, 8), so no run is cut off by the cap and
  logged as the agent's crash. `make preflight` shows the same count.

An account that has bought under $10 of credit gets 50 free calls a day (1,000 above that),
about 16 runs, reset at 00:00 UTC. So the collection is about 10 runs per release over two
days (`RUNS=5`, then `RESUME=1`), not the 40 of spec §14. At that size the statement's
interval is wide. The spend-regression detector waits for 30 baseline runs (`confirm_runs`), so
it can't fire; the per-run blind-spend issue can. The write-up says so and quotes only what
these runs show. The three Parline issues left from earlier runs were kept (a decision of
2026-12-27): filter an issue's events by `environment:challenge` to see only the
collection's.

**End-to-end test in real Sentry without an LLM or GitHub key.** Put a *separate* project's
DSN in `SENTRY_DSN_WIRING`, then:

```bash
for r in v3 v1 v2; do python -m agents.repo_scout.run --release $r --offline --send --runs 40; done
python tools/sentry_check.py --project ORG/parline-wiring --env wiring --log out/wiring/runs.jsonl
```

These are scripted runs sent through the real hook, and they fire all three issue kinds. The
runner refuses `--send` if the wiring DSN is the main one, so synthetic data never reaches the
evidence project. Last result: 35/35 checks pass (120 runs, 2026-12-24).

**The real model before a GitHub token exists.** `--fake-github` runs the live model client
(real tool calls, billed cost, serving host) against the same fake GitHub. It goes to the
wiring project as environment `wiring-llm`, under the same guard:

```bash
for r in v3 v1 v2; do python -m agents.repo_scout.run --release $r --fake-github --rounds 1; done
python tools/sentry_check.py --project ORG/parline-wiring --env wiring-llm --log out/wiring-llm/runs.jsonl
```

Last result: 30/30 checks pass for 36 runs. Sentry kept the billed cost Parline wrote into
`gen_ai.cost.total_tokens` on all 100 billed model spans, for a model Sentry prices itself
(spec Appendix C question 2). The GitHub side is synthetic, so none of its numbers are quoted.

## Configuration

`Parline(**overrides)` accepts any `ParlineConfig` field (`src/parline/config.py`):

```python
Parline(evidence={"repo-scout": {"get_latest_release"}},   # tools whose success must back an answer
        write_cost="billed_only", over_par_issue_ratio=2.0,
        par=ParConfig(pinned={"scout/release_lookup": {"cost": 0.002, "calls": 3}}))
```

State (par book, regression watch, price cache, run log) lives under `out/` and is written
atomically; a torn file is quarantined, never fatal. Call `hook.flush()` at exit.

## Reports

```
parline statement --jsonl out/runs.jsonl --from A --to B [--fail-above 0.15]   # exit 3 = CI gate
parline hosts     --jsonl out/runs.jsonl                                       # host scorecard
parline par       --path out/par.json                                          # the par book
parline prices    --refresh qwen/qwen3.8-27b                                   # live price cache
```

The statement gives runs, success, spend, **spend per success** with a 90% bootstrap
interval, over-par excess, blind share and the shortfall per run, overall and per task.
Every % change carries its interval and every number its sample size.

## Detector behaviour

Spend Regression fires when the 90% interval of the change in spend per success sits
entirely above +15% (Sentry's endpoint-regression threshold), first at 30 runs of a new
release, then every 10. Measured with `make sim` (the real `RegressionWatch`, 200 trials,
40 runs per release; ADR-0005):

| Scenario | True change | Fired: final config (first look 30, then every 10) | Fired: prototype config (first look 8, then every 4) |
|---|---|---|---|
| none | +0% per success | 1.0% | 2.0% |
| +10% per run | +10% per success | 4.0% | 10.0% |
| +30% per success | +30% per success | 29.0% | 38.5% |
| success 75% -> 50% | +50% per success | 46.5% | 60.0% |
| +50% per run | +50% per success | 64.0% | 73.5% |

Setup: 200 trials per scenario, 40 runs per release, cost lognormal σ=0.35, baseline success 75%, fire when the 90% lower bound > +15% (B=600).

Read: false alarms are rare; detection at 40 runs per release is reliable only for large
changes. More runs per release is the remedy. Thresholds are not tuned on any run data.

## Engineering guarantees

- The hook **never raises and never corrupts a span**: writes are applied in one update at
  the end; any internal error leaves the span exactly as it arrived (logged once per type).
- **No re-entrancy deadlock**: spans created while Parline works pass straight through
  (thread-local guard); the lock never covers pricing, I/O or `capture_event`.
- **No stray spans**: live price fetches call the HTTP transport directly on a worker
  thread inside an isolated scope (tested: zero `openrouter` spans during a run).
- **Bounded memory**: 2,000 traces, 5,000 conversations, 1,000 steps per trace.
- **Never invents a cost**: unknown models stay `unpriced`; the resolver refuses
  cross-size matches (property-tested over every sized catalog id) and bare family names.
- Facts about SDK 3.1 the design relies on are measured, not assumed (ADR-0001).

## Site

Live at **https://parline-xi.vercel.app**: a landing page with a ledger playground, and a
six-step onboarding at [/start/](https://parline-xi.vercel.app/start/) that writes your
`sentry_sdk.init` and links into your own Sentry. It explains and demonstrates; it is not a
dashboard, and nothing typed into it leaves the browser.

Every number and rule on it comes from the Python code. `tools/site_data.py` calls it and writes
`site/src/data/*.json`; pytest fails when those files drift from the code, and Vitest holds the
TypeScript ports (ledger, money formatting, `write_cost`) to the Python output.

**A deploy ships real runs only.** The hero's runs, the traces and the release statements are
built from one run folder. Every run that sends to Sentry keeps a local copy of what it sent
(`envelopes.jsonl` next to `runs.jsonl`; it holds raw model output, so it is never committed or
copied into `evidence/`). `make site-data REAL=out` builds all three from the collection, each
run as its spans recorded it, and labels them by environment (`challenge` is real; the pilot is
refused). The production build refuses any of them that is not real (`site/src/lib/sources.ts`).
The calculators and the detector simulation present no measurements and are not affected.

Until the collection exists, the committed data is scripted and says so ("scripted demo ·
synthetic numbers"): it serves local work and the tests. The live site still shows that
labelled data, from the deploy of 2026-12-23; its next deploy is the collection's.

```
make site-data            # generated and scripted data (after make offline): local work, tests
make site-data REAL=out   # every dataset from the collection's real runs (never replaced by a plain run)
make site                 # npm ci, typecheck, lint, tests, build (Node 22.22+ or 24.15+; CI uses 24)
cd site && npm run dev    # http://localhost:5173
```

Production is a static deploy of `site/dist`, built with `VITE_SITE_URL=https://parline-xi.vercel.app`
so social previews carry absolute URLs; that build is the one that refuses data that is not real
(`PARLINE_ALLOW_SCRIPTED=1` overrides it, with a warning). `site/public/vercel.json` sets the
cache and security headers. Setting `VITE_REPO_URL` adds a Source link and a `pip install git+…`
line.

## Layout

```
src/parline/      conventions · config · types · store · hook
  path/           classify (tool outcomes) · signature · motifs
  pricing/        feed (snapshot/live) · resolve · mark
  accounting/     par · ledger
  detect/         issues · regression
  report/         statement · hosts · cli
agents/repo_scout/  Repo Scout, the agent Parline is measured on (v1 → v3), offline fixtures, grader
sim/              detector false-alarm / power simulation
tools/            sentry_spike.py · make_fixture_runs.py · site_data.py (the site's data)
site/             landing page and onboarding (Vite, React, TypeScript); see Site
tests/            unit · property · integration (real sentry-sdk, in-memory transport)
prototype/        the earlier prototype (prior work, not packaged)
```

## Limits

- Prices model tokens only: tool fees, search APIs and GPU time are not priced; cached-input
  discounts are not applied. The market is OpenRouter's host list.
- Par needs a task label; mixed tasks under one label give a meaningless par.
- A sub-agent is its own run (own par and ledger) and one step of its parent's path; its
  cost is not added to the parent's ledger.
- State is per process; a run split across processes is judged on this process's spans.
- Outcome classification is rule-based; domain-specific "empty" needs a custom classifier.
- Parline observes and reports; it does not stop runs.
- With Sentry's OpenAI and OpenAI Agents integrations, the cost is the market price only:
  the spans carry no billed cost or serving host (sentry-python#8497).

## Prior work and credits

Built for the DEV × Sentry Agent Tracing Challenge (Dec 2026). It reuses ideas and code
from the author's earlier prototype in `prototype/` (Pathprint path fingerprints and a first
Parline hook). Price data: OpenRouter's public models and endpoints API (snapshot of
2026-12-20T11:06:43Z in `src/parline/data/snapshot.json`). Built on the Sentry Python SDK.

## Licence

MIT. See [LICENSE](LICENSE).
