"""Sentry verification spike (spec section 11). Run once per Sentry project, by hand.

    python tools/sentry_spike.py            # reads SENTRY_DSN from the environment or .env

Sends ONE hand-built agent run straight through the SDK, without Parline. Parline's
outputs are only useful if Sentry stores and queries them the way the spec assumes;
this script tests those assumptions, not Parline's code:

    invoke_agent spike-agent            parline.* strings + numbers (checks 1, 2)
      chat qwen/qwen3.8-27b             a model Sentry can price itself
      execute_tool get_latest_release   GitHub's 404 body with status ok
      chat spike-local-27b              unknown model + numeric gen_ai.cost.* (check 3)
    error event "parline spike"         contexts.trace -> the second chat span (check 4)
    conversation id                     (check 5)        release parline-spike@1 (check 6)

It prints the trace id and writes ``evidence/spike-<UTC date>.md``, a checklist to
fill in by looking at Sentry. If a check fails, apply the fallback the spec gives
for it in section 11 and record the decision in the same file.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

import sentry_sdk
from sentry_sdk.ai.utils import set_conversation_id

ROOT = Path(__file__).resolve().parent.parent
RELEASE = "parline-spike@1"
ENVIRONMENT = "spike"


def load_dotenv(path: Path) -> None:
    """Minimal KEY=VALUE reader. Never overrides variables already set."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _parts(text: str | None = None, tool: str | None = None) -> str:
    parts: list[dict[str, str]] = []
    if text:
        parts.append({"type": "text", "content": text})
    if tool:
        parts.append({"type": "tool_call", "name": tool, "arguments": "{}"})
    return json.dumps([{"role": "assistant", "parts": parts}])


def send_run(conversation_id: str) -> dict[str, str]:
    sentry_sdk.new_trace()
    set_conversation_id(conversation_id)
    ids: dict[str, str] = {}
    with sentry_sdk.start_span(name="invoke_agent spike-agent", attributes={
        "sentry.op": "gen_ai.invoke_agent",
        "gen_ai.operation.name": "invoke_agent",
        "gen_ai.agent.name": "spike-agent",
        "parline.task": "release_lookup",
        # check 1: strings that must group; check 2: numbers that must aggregate
        "parline.verdict": "over_par",
        "parline.dominant": "waste",
        "parline.path.verdict": "degraded",
        "parline.over_par.usd": 0.0022,
        "parline.cost.actual": 0.0052,
        "parline.par": 0.0030,
        "parline.efficiency": 0.577,
        "parline.par.n": 12,
    }) as agent:
        ids["trace_id"], ids["agent_span_id"] = agent.trace_id, agent.span_id
        with sentry_sdk.start_span(name="chat qwen/qwen3.8-27b", attributes={
            "sentry.op": "gen_ai.chat",
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "openrouter",
            "gen_ai.request.model": "qwen/qwen3.8-27b",
            "gen_ai.response.model": "qwen/qwen3.8-27b",
            "gen_ai.usage.input_tokens": 1200,
            "gen_ai.usage.output_tokens": 150,
            "gen_ai.usage.total_tokens": 1350,
            "gen_ai.output.messages": _parts(tool="get_latest_release"),
        }):
            time.sleep(0.05)
        with sentry_sdk.start_span(name="execute_tool get_latest_release", attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": "get_latest_release",
            "gen_ai.tool.call.arguments": '{"owner": "vllm", "repo": "vllm"}',
            "gen_ai.tool.call.result": '{"message": "Not Found", "status": "404"}',
            "http.response.status_code": 404,
            "parline.outcome": "notfound",
            "parline.failed": True,
        }):
            time.sleep(0.02)
        with sentry_sdk.start_span(name="chat spike-local-27b", attributes={
            "sentry.op": "gen_ai.chat",
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "ollama",
            "gen_ai.request.model": "spike-local-27b",
            "gen_ai.response.model": "spike-local-27b",
            "gen_ai.usage.input_tokens": 1500,
            "gen_ai.usage.output_tokens": 120,
            "gen_ai.usage.total_tokens": 1620,
            # check 3: does Sentry keep an app-written cost on a model it cannot price?
            "gen_ai.cost.input_tokens": 0.0011,
            "gen_ai.cost.output_tokens": 0.0003,
            "gen_ai.cost.total_tokens": 0.0014,
            "parline.cost.basis": "market_mid_equivalent",
            "gen_ai.output.messages": _parts(text="The latest vLLM release is v0.6.0."),
        }) as chat2:
            ids["costly_span_id"] = chat2.span_id
            time.sleep(0.05)

    # check 4: an event whose trace context points at a CHILD span, not the agent span
    sentry_sdk.capture_event({
        "level": "warning",
        "logger": "parline",
        "message": "parline spike: issue linked to a child model span",
        "fingerprint": ["parline-spike", ids["trace_id"][:8]],
        "tags": {"parline.task": "release_lookup", "parline.dominant": "waste",
                 "conversation_id": conversation_id},
        "contexts": {"trace": {"trace_id": ids["trace_id"], "span_id": ids["costly_span_id"],
                               "op": "gen_ai.chat"}},
    })
    return ids


CHECKS = """\
| # | Check | Where to look | Pass criterion | Result |
|---|---|---|---|---|
| 1 | `parline.*` strings group | Explore → Spans, `span.op:gen_ai.invoke_agent`, group by `parline.dominant` | shows `waste` | ☐ pass ☐ fail |
| 2 | `parline.*` numbers aggregate | same query, `sum(parline.over_par.usd)` | returns 0.0022 | ☐ pass ☐ fail |
| 3 | app-written `gen_ai.cost.total_tokens` kept | AI Agents → the run → model `spike-local-27b` cost | shows $0.0014 | ☐ pass ☐ fail |
| 4 | event links to a child span | Issues → "parline spike…" → trace link | opens trace `{trace_id}` at span `{costly_span_id}` | ☐ pass ☐ fail |
| 5 | conversation groups runs | AI Agents → Conversations → `{conversation_id}` | the run is listed | ☐ pass ☐ fail |
| 6 | release on spans and issues | filter `release:{release}` in Explore and Issues | both match | ☐ pass ☐ fail |
"""


def main() -> int:
    load_dotenv(ROOT / ".env")
    dsn = os.environ.get("SENTRY_DSN")
    if not dsn:
        print("SENTRY_DSN is not set (environment or .env). Nothing sent.", file=sys.stderr)
        return 1
    sentry_sdk.init(dsn=dsn, release=RELEASE, environment=ENVIRONMENT, traces_sample_rate=1.0)
    conversation_id = f"spike-{uuid.uuid4().hex[:8]}"
    ids = send_run(conversation_id)
    sentry_sdk.flush(timeout=10)

    date = time.strftime("%Y-%m-%d", time.gmtime())
    out = ROOT / "evidence" / f"spike-{date}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        f"# Sentry verification spike, {date}\n\n"
        f"sentry-sdk {sentry_sdk.VERSION} · release `{RELEASE}` · environment `{ENVIRONMENT}`\n\n"
        f"- trace id: `{ids['trace_id']}`\n- agent span: `{ids['agent_span_id']}`\n"
        f"- costly child span: `{ids['costly_span_id']}`\n- conversation: `{conversation_id}`\n\n"
        + CHECKS.format(release=RELEASE, conversation_id=conversation_id, **ids)
        + "\nDecisions for any failed check (spec section 11 fallback column):\n\n- \n",
        encoding="utf-8",
    )
    print(f"sent trace {ids['trace_id']} (conversation {conversation_id}, release {RELEASE})")
    print(f"checklist written to {out.relative_to(ROOT)}; allow ~1 minute for ingestion")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
