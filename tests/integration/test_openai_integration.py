"""End to end: Sentry's own OpenAIIntegration records the model calls, Parline reads them.

The openai client talks to a fake OpenRouter (httpx.MockTransport): no network. The agent
and tool spans are made by hand, as an app without an agent framework would. If a future
sentry-sdk moves the reply again, these runs stop ending where they should, and this fails.
"""

import json

import httpx
import pytest
import sentry_sdk

from parline import Parline

openai = pytest.importorskip("openai")
from sentry_sdk.integrations.openai import OpenAIIntegration  # noqa: E402  (needs openai)

pytestmark = pytest.mark.integration
MODEL = "qwen/qwen3.8-27b"
NOT_FOUND = {"message": "Not Found", "documentation_url": "https://docs.github.com/rest"}


def completion(message, finish, n):
    return {"id": f"gen-{n}", "object": "chat.completion", "created": 1, "model": MODEL,
            "provider": "Crusoe",
            "choices": [{"index": 0, "finish_reason": finish, "message": message}],
            "usage": {"prompt_tokens": 1200, "completion_tokens": 80, "total_tokens": 1280,
                      "cost": 0.000123}}


def asks(tool, n):
    return completion({"role": "assistant", "content": None, "tool_calls": [
        {"id": f"call_{n}", "type": "function",
         "function": {"name": tool, "arguments": json.dumps({"repo": "psf/requests"})}}]},
        "tool_calls", n)


def says(text, n):
    return completion({"role": "assistant", "content": text}, "stop", n)


def run(replies, tool_result, agent="scout"):
    """One agent run: up to len(replies) model calls; each requested tool runs and answers."""
    replies = iter(replies)
    client = openai.OpenAI(api_key="test", base_url="https://openrouter.ai/api/v1",
                           http_client=httpx.Client(transport=httpx.MockTransport(
                               lambda request: httpx.Response(200, json=next(replies)))))
    messages = [{"role": "user", "content": "Latest release of psf/requests?"}]
    sentry_sdk.new_trace()
    with sentry_sdk.start_span(name=f"invoke_agent {agent}", attributes={
            "sentry.op": "gen_ai.invoke_agent", "gen_ai.agent.name": agent,
            "parline.task": "release"}):
        for _ in range(2):
            reply = client.chat.completions.create(model=MODEL, messages=messages).choices[0]
            calls = reply.message.tool_calls or []
            if not calls or all(c.function.name.startswith("transfer_to_") for c in calls):
                return                       # answered, or handed the run to another agent
            messages.append(reply.message.model_dump(exclude_none=True))
            for call in reply.message.tool_calls:
                with sentry_sdk.start_span(name=f"execute_tool {call.function.name}", attributes={
                        "sentry.op": "gen_ai.execute_tool",
                        "gen_ai.tool.name": call.function.name,
                        "gen_ai.tool.call.arguments": call.function.arguments}) as span:
                    span.set_attribute("gen_ai.tool.call.result", json.dumps(tool_result))
                messages.append({"role": "tool", "tool_call_id": call.id,
                                 "content": json.dumps(tool_result)})


@pytest.fixture
def traced(cfg, sentry_capture):
    transport, init = sentry_capture
    hook = Parline(cfg)
    init(hook, integrations=[OpenAIIntegration()], default_integrations=False)
    return hook, transport


@pytest.mark.parametrize("replies,result,signature,verdict", [
    ([asks("get_latest_release", 1), says("v2.32.3", 2)], {"tag_name": "v2.32.3"},
     "get_latest_release:ok > =>answer", "no_par_yet"),
    ([asks("get_latest_release", 1), says("v9.9.9", 2)], NOT_FOUND,
     "get_latest_release:notfound > =>answer", "blind"),
    ([asks("get_latest_release", 1), asks("get_latest_release", 2)], {"tag_name": "v2.32.3"},
     "get_latest_release:okx2 > =>budget", "blind"),
    ([asks("get_latest_release", 1), says("", 2)], {"tag_name": "v2.32.3"},
     "get_latest_release:ok > =>silent", "blind"),
    ([asks("transfer_to_billing", 1)], {}, "=>handoff", "no_par_yet"),
])
def test_runs_end_where_they_ended(traced, replies, result, signature, verdict):
    hook, _ = traced
    run(replies, result)
    sentry_sdk.flush()
    [record] = hook.runs
    assert (record.signature, record.verdict) == (signature, verdict)


def test_model_calls_are_priced_from_the_integrations_spans(traced):
    hook, transport = traced
    run([asks("get_latest_release", 1), says("v2.32.3", 2)], {"tag_name": "v2.32.3"})
    sentry_sdk.flush()
    chats = [s for s in transport.spans()
             if s["attributes"].get("sentry.op", {}).get("value") == "gen_ai.chat"]
    assert len(chats) == 2
    for s in chats:
        a = {k: v["value"] for k, v in s["attributes"].items()}
        assert a["gen_ai.provider.name"] == "openai"        # the integration's fixed value
        assert a["parline.model_id"] == MODEL and a["parline.priced"] is True
        assert a["parline.cost.mid"] > 0
        assert "parline.cost.paid" not in a                  # no bill or host on these spans
    assert hook.runs[0].cost_mid == pytest.approx(sum(
        s["attributes"]["parline.cost.mid"]["value"] for s in chats))
