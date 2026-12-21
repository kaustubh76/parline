# Pathprint: path fingerprints and behaviour issues for Sentry Agent Tracing

Sentry groups *exceptions* into issues. Agents rarely throw: they guess, loop,
take shortcuts, and answer anyway. Pathprint gives agent **behaviour** the same
treatment exceptions already get: a fingerprint, an issue, a first-seen
release, a regression, an alert.

It is one `before_send_span` hook. No extra backend, no LLM judge, no change to
your agent code.

```python
import sentry_sdk
from pathprint import Pathprint

sentry_sdk.init(
    dsn=..., release="repo-scout@v3", traces_sample_rate=1.0,
    before_send_span=Pathprint(
        # optional: which tools must back a final answer
        evidence={"repo-scout": {"get_latest_release", "search_issues"}},
    ),
)
```

Requires `sentry-sdk>=3.0` (spans are streamed, so the hook sees every model and
tool span before its agent span). Works with manual instrumentation and with any
integration that emits standard `gen_ai.*` spans.

## What it adds to every agent run

When a `gen_ai.invoke_agent` span ends, Pathprint has already seen its model
and tool spans. It:

1. **Classifies each tool call semantically**: `ok | empty | notfound | ratelimit | denied | invalid | timeout | error`.
   A tool that returns `{"message": "Not Found"}` with span status `ok` is
   `notfound`, not a success. Written to the tool span as `pathprint.outcome`.
2. **Builds a path signature**, for example
   `get_latest_release:notfoundx2 > search_repos:ok > get_latest_release:ok > =>answer`.
   Repeats are bucketed (`x2`, `x3-5`, `x6+`) and A/B cycles fold to
   `(a|b)xN`, so a 7-step loop and a 40-step loop are the same path.
3. **Detects motifs** (deterministic rules):

   | motif | verdict | meaning |
   |---|---|---|
   | `answered_without_data` | broken | final answer, but every tool call failed |
   | `ungrounded_answer` | broken | answered without a successful call to an evidence tool |
   | `budget_exhausted` / `silent_end` / `crash` | broken | no usable answer |
   | `retry_loop` | degraded | ≥3 consecutive calls to one tool, failing |
   | `arg_guessing` | degraded | one tool failed with ≥2 different argument sets |
   | `same_args_retry` | degraded | re-sent a call that already failed |
   | `oscillation` | degraded | A→B→A→B |
   | `dead_tool` | degraded | tool called ≥2 times, never succeeded |

4. **Writes it all onto the agent span**: `pathprint.id`, `pathprint.signature`,
   `pathprint.verdict`, `pathprint.motifs`, `pathprint.tool_calls`,
   `pathprint.failed_tool_calls`, `pathprint.hidden_tool_failures`,
   `pathprint.wasted_tool_calls`, `pathprint.tokens.total`, `pathprint.tokens.wasted`.
5. **Captures an issue for broken and degraded paths**, fingerprinted
   `["pathprint", agent, path_id]` and linked to the run's trace. 300 runs
   that loop the same way are one issue with 300 events. Sentry records which
   release it first appeared in and reopens it if it comes back after you
   resolve it.

## Using it in Sentry

* **Explore → Spans**, query `span.op:gen_ai.invoke_agent`, group by
  `pathprint.signature` (or `pathprint.id`), visualise `count()` and
  `avg(pathprint.tokens.total)`. Add `release` to the group-by to compare versions.
* Hidden tool failures (Tool Errors widget misses these):
  `span.op:gen_ai.execute_tool pathprint.failed:true`, group by `gen_ai.tool.name`, `pathprint.outcome`.
* **Issues**: filter `logger:pathprint`, or tag `pathprint.verdict:broken`.
* **Alerts**: an issue alert on new issues with tag `pathprint.verdict` = `broken`
  catches a new bad behaviour the first time it happens. Regressions
  (resolved, then seen again) come from Sentry's normal issue lifecycle.
* Dashboard widgets: share of runs by `pathprint.verdict` over time;
  top paths by count; `sum(pathprint.tokens.wasted)` by `gen_ai.agent.name`.

## Release diff

```bash
# local log written by the hook (local_log="out/runs.jsonl")
python -m pathprint.diff --from repo-scout@v1 --to repo-scout@v2 --jsonl out/runs.jsonl

# straight from Sentry (SENTRY_AUTH_TOKEN with org:read)
python -m pathprint.diff --from repo-scout@v1 --to repo-scout@v2 \
    --sentry-org my-org --sentry-project <id> --sentry-host https://us.sentry.io
```

Prints what a cost/error dashboard would say next to what the path
distribution says, plus new and vanished paths. The Sentry mode uses the
Explore events API on the spans dataset. Check the numeric-attribute field
syntax (`tags[name,number]`) against your org once, and if it is rejected,
use the attribute names from `GET /organizations/{org}/trace-items/attributes/`.

## The demo agent: Repo Scout

A small GitHub research agent (`repo_scout/`) with four tools over the public
GitHub API, instrumented by hand with Sentry's `gen_ai` span conventions,
using any OpenAI-compatible endpoint (an open-weight model on Fireworks,
Together, Groq, OpenRouter, vLLM or a local Ollama).

| release | change | what to look for |
|---|---|---|
| v1 | naive tools (`resp.json()` whatever the status), terse tool descriptions | guessed repo names come back as `{"message":"Not Found"}` with span status `ok` |
| v2 | errors raised with hints; prompt says resolve with `search_repos` first; plus a token-saving rule: answer from the README when it shows a version | guessing should disappear; check whether README-only answers appear |
| v3 | keeps v2's fix, makes `get_latest_release` the required evidence | ungrounded answers should go away |

```bash
pip install -e .            # or: pip install sentry-sdk httpx
export SENTRY_DSN=... GITHUB_TOKEN=...
export LLM_BASE_URL=https://api.fireworks.ai/inference/v1 LLM_API_KEY=... LLM_MODEL=<open-weight model id with tool calling>
python -m repo_scout.run --release v1 --rounds 3
python -m repo_scout.run --release v2 --rounds 3
python -m repo_scout.run --release v3 --rounds 3
python -m pathprint.diff --from repo-scout@v1 --to repo-scout@v2 --jsonl out/runs.jsonl
```

`--offline` swaps in a scripted model and a fake GitHub, and writes envelopes
to `out/envelopes.jsonl` instead of sending them. It exists for tests and dry
runs; its numbers are synthetic and must not be used in a write-up.

## Tests

```bash
python -m pytest -q tests
```

Covers classification, signature stability, motif rules, waste accounting,
sub-agent nesting, issue fingerprint and trace linkage, the chained user hook,
the diff, and the real OpenAI-compatible client against a mocked wire.

## Limits

* Classification is rule-based. Domain-specific "empty" (a price of 0, a stale
  record) needs a per-tool classifier: `Pathprint(classifiers={"tool": fn})`.
* The hook buffers spans per trace in memory (bounded LRU). If a single agent
  run is split across processes, each process sees only its own part.
* `ungrounded_answer` only knows what you declare as evidence.
* Sentry ingests the `pathprint.*` attributes like any others; it does not yet
  have a native "path" concept, and that gap is the point of this POC.
