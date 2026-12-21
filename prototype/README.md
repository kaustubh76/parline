# Parline: what should this agent run have cost?

Sentry tells you what an agent run cost. Parline tells you what it **should**
have cost, and where every dollar above that went.

* **Par**: the cost of a clean run of the same task, learned from your own
  traces (median of clean runs, with a bootstrap confidence interval).
* **Shortfall**: each run's cost above par, split into causes that always add
  up: `failure` (the run delivered nothing), `waste` (turns spent deciding to
  retry a failed tool), `detour` (more turns than par), `bloat` (turns that
  cost more than par's), `provider` (paid above the market mid for the same tokens).
* **Market marks**: every model call priced at live per-host market rates, so
  open-weight and local models stop showing $0 in Sentry.

One line:

```python
import sentry_sdk
from parline import Parline

sentry_sdk.init(dsn=..., release="my-agent@1.4.0", traces_sample_rate=1.0,
                before_send_span=Parline())
```

Then tag each run with its task class so par compares like with like:

```python
with sentry_sdk.start_span(name="invoke_agent scout", attributes={
        "sentry.op": "gen_ai.invoke_agent", "gen_ai.agent.name": "scout",
        "parline.task": "release_lookup"}):
    ...
```

Needs `sentry-sdk>=3.0` (spans are streamed and seen one by one in
`before_send_span`).

## What lands in Sentry

**Every model span** (`gen_ai.chat`):

| attribute | meaning |
|---|---|
| `parline.model_id` / `parline.match` | market id the span's model resolved to, and how (`exact`, `huggingface`, `fuzzy:0.9`, `alias`) |
| `parline.cost.mid` | these tokens at the median host price for this model |
| `parline.cost.best` / `parline.best_host` / `parline.best_host.quantization` | cheapest host for the same tokens, and how it serves the model (fp4, fp8, ...) |
| `parline.cost.paid` / `parline.host` / `parline.provider_gap` | when the span's provider is a known host: what you paid, and paid − mid |
| `parline.mark.asof` / `parline.hosts` | price snapshot time, number of priced hosts |
| `gen_ai.cost.*` | **only for models Sentry cannot price** (local, renamed, self-hosted): the market-equivalent cost, labelled by `parline.cost.basis`. Sentry keeps a numeric `gen_ai.cost.total_tokens` instead of estimating, so the built-in cost widgets start working. Set `write_cost="never"` to opt out. |

**Every agent span** (`gen_ai.invoke_agent`):

| attribute | meaning |
|---|---|
| `parline.task`, `parline.verdict` | `on_par`, `over_par`, `far_over_par`, `blind` (failed), `no_par_yet`, `unpriced` |
| `parline.cost.mid`, `parline.cost.actual` | run cost at market mid, and with known host prices applied |
| `parline.par`, `parline.par.lo`, `parline.par.hi`, `parline.par.n` | par and its 90% interval, from n clean runs |
| `parline.over_par.usd`, `parline.ratio`, `parline.efficiency` | excess, actual/par, par/actual |
| `parline.c.failure` … `parline.c.provider` | the shortfall split |
| `parline.dominant`, `parline.top_span` | the largest cause, and the span carrying most of it |
| `parline.duration_over_par_s` | wall time above a clean run's |
| `parline.host` | host that served most of the run's model calls |
| `parline.conversation.*` | running spend, runs, blind spend and over-par for the conversation |
| `pathprint.*` | the run's path signature, motifs and verdict (see `pathprint/README.md`) |

**Issues**: a failed run that spent money (`blind`) and a run at 2× par or
more (once par is no longer provisional) become Sentry issues fingerprinted
by `(agent, task, cause)`. 400 runs that blow par the same way are one issue.
The issue's trace context points at the **span carrying most of the excess**,
so opening it lands on the turn that cost the money.

Par learns only from clean runs (healthy path, every call priced), so a bad
release cannot raise the bar it is judged against. Until a task has 5 clean
runs its par is `provisional` and raises no issues. A fixed budget can be
pinned instead: `ParBook(pinned={"scout/release_lookup": {"cost": 0.002, "calls": 3}})`.

**Spend Regression issues**: Sentry already opens *Endpoint Regression*
issues when an endpoint's p95 latency rises and stays up. Agent runs are not
endpoints and cost is not latency, so Parline adds the missing sibling. For
each (agent, task) it compares **spend per successful run** in the current
release with the previous one, using a bootstrap 90% interval. When the whole
interval sits above +15% (the relative threshold Sentry's endpoint detector
uses), it opens one issue for that release:

```
Spend Regression [repo-scout/release_lookup]: spend per successful run +200% in repo-scout@v2
  baseline repo-scout@v1 · interval +56% .. +502% · success 67% -> 25%
  driver: failure (more per run) · runs 24 -> 8
```

Spend per *successful* run is deliberate: a release that makes each run
cheaper but fails more often is a regression, and a per-run cost chart hides
it. Persist state with `RegressionWatch(path=...)`.

**Conversation totals**: every agent span in a conversation carries the
conversation's running `parline.conversation.spend`, `.runs`, `.blind_spend`
and `.over_par`, so the Conversations view shows what a whole chat cost and
how much of it bought nothing.

## Using it in Sentry

* Explore → Spans, `span.op:gen_ai.invoke_agent`: `sum(parline.over_par.usd)`
  grouped by `parline.dominant`; `avg(parline.efficiency)` grouped by `release`;
  `count()` grouped by `parline.verdict`.
* The AI Agents dashboard's cost widgets work for local models once
  `gen_ai.cost.total_tokens` is set. Keep the `gen_ai.operation.type:ai_client`
  filter on cost widgets: agent spans repeat model-call values.
* Issues: `logger:parline`, tag `parline.verdict:blind` for blind spend.
* Alert: new issue with tag `parline.dominant` (any), or a metric alert on
  `sum(parline.c.failure)` per hour.

## Release statement

```bash
python -m parline.statement --jsonl out/runs.jsonl --from my-agent@1.3 --to my-agent@1.4
```

Per release and task: runs, success rate, spend, spend per successful run,
over-par spend, blind spend share (failure + waste), median ratio to par, and
the shortfall by cause. The diff gives the change in spend per successful run
with a bootstrap 90% interval and says whether it is significant.

Host scorecard (`--hosts`): spend per run and spend per **successful** run
for each host that served your runs. Price per token is not the bill: a cheap
host that breaks tool calls fails runs, and a failed run's whole spend is
wasted.

```bash
python -m parline.statement --jsonl out/runs.jsonl --hosts
```

## Prices

`PriceFeed()` uses the bundled snapshot (`parline/data/snapshot.json`,
recorded from OpenRouter's public API on 2026-12-20: 479 models, per-host
prices for 9 open-weight models). `PriceFeed(live=True, cache_path=...)`
fetches current prices per model on first use and refreshes hourly. Fetches
run detached from the current span, so they never appear in your traces.

The resolver maps Ollama (`qwen3.8:27b`), Hugging Face (`Qwen/Qwen3.8-27B`),
Fireworks (`accounts/fireworks/models/qwen3p8-27b`) and GGUF names to market
ids. It refuses a match when parameter counts disagree. A 4B model is never
priced as a 27B model, and an unknown model stays `unpriced` rather than
guessed. `aliases={"my-name": "org/model"}` overrides.

## Demo agent: Repo Scout

A GitHub research agent (`repo_scout/`) with three releases:

| release | change |
|---|---|
| v1 | naive tools; guessed repo names return GitHub's 404 body as a "success" |
| v2 | fixes guessing, adds a token-saving rule: answer from the README when it shows a version |
| v3 | keeps the fix, requires the releases API as the source of truth |

```bash
pip install -e .
export SENTRY_DSN=... GITHUB_TOKEN=...
export LLM_BASE_URL=... LLM_API_KEY=... LLM_MODEL=... LLM_PROVIDER=...   # any OpenAI-compatible endpoint
for r in v1 v2 v3; do python -m repo_scout.run --release $r --rounds 5 --live-prices; done
python -m parline.statement --jsonl out/runs.jsonl --from repo-scout@v1 --to repo-scout@v3
```

`--offline` runs a scripted model against a fake GitHub and writes envelopes
to `out/envelopes.jsonl`. Use it to check wiring. Its numbers are synthetic
and must not appear in a write-up.

## Tests

```bash
python -m pytest -q tests     # 60 tests
```

## Limits

* Token prices only. Tool fees, search APIs and GPU time are not priced.
* Cached-input discounts are not applied to marks yet.
* The market is OpenRouter's host list. A model it does not list has no mark.
* Par needs a task label. Without `parline.task` every run of an agent shares
  one par, which is only meaningful if its tasks are alike.
* The hook buffers spans per trace in memory (bounded). A run split across
  processes is accounted per process.
