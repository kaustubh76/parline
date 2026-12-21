"""Repo Scout: a small tool-calling agent, instrumented by hand with Sentry's
gen_ai span conventions (invoke_agent > chat / execute_tool siblings).

Nothing in here knows about Pathprint. The agent emits standard spans; the
Pathprint hook passed to sentry_sdk.init does the rest. That separation is the
point: the same hook works on agents you did not write.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Tuple

import sentry_sdk

from .prompts import PROMPTS
from .tools import ToolError, tool_specs

AGENT_NAME = "repo-scout"
MAX_STEPS = 8


def _to_parts(msg: Dict[str, Any]) -> Dict[str, Any]:
    """OpenAI chat message -> Sentry {role, parts} message."""
    role = msg["role"]
    parts: List[Dict[str, Any]] = []
    if msg.get("content"):
        if role == "tool":
            parts.append({"type": "tool_call_response", "id": msg.get("tool_call_id"),
                          "result": msg["content"]})
        else:
            parts.append({"type": "text", "content": msg["content"]})
    for tc in msg.get("tool_calls") or []:
        parts.append({"type": "tool_call", "id": tc["id"], "name": tc["function"]["name"],
                      "arguments": tc["function"]["arguments"]})
    return {"role": role, "parts": parts}


def _dump(msgs: List[Dict[str, Any]]) -> str:
    return json.dumps([_to_parts(m) for m in msgs if m["role"] != "system"])


def _chat(messages: List[Dict[str, Any]], specs: List[Dict[str, Any]], llm: Any) -> Any:
    with sentry_sdk.start_span(name=f"chat {llm.model}", attributes={
        "sentry.op": "gen_ai.chat",
        "gen_ai.operation.name": "chat",
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.provider.name": llm.provider,
        "gen_ai.request.model": llm.model,
        "gen_ai.request.temperature": 0.2,
        "gen_ai.input.messages": _dump(messages),
    }) as chat:
        c = llm.complete(messages, specs)
        chat.set_attribute("gen_ai.response.model", c.model)
        chat.set_attribute("gen_ai.response.id", c.response_id)
        chat.set_attribute("gen_ai.response.finish_reasons", json.dumps([c.finish_reason]))
        chat.set_attribute("gen_ai.output.messages", json.dumps([_to_parts(c.message)]))
        chat.set_attribute("gen_ai.usage.input_tokens", c.input_tokens)
        chat.set_attribute("gen_ai.usage.output_tokens", c.output_tokens)
        chat.set_attribute("gen_ai.usage.total_tokens", c.input_tokens + c.output_tokens)
    return c


def _tool(tc: Dict[str, Any], tools: Dict[str, Callable[..., Any]]) -> Tuple[str, str]:
    name = tc["function"]["name"]
    raw_args = tc["function"]["arguments"] or "{}"
    with sentry_sdk.start_span(name=f"execute_tool {name}", attributes={
        "sentry.op": "gen_ai.execute_tool",
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.tool.name": name,
        "gen_ai.tool.call.arguments": raw_args,
    }) as ts:
        try:
            args = json.loads(raw_args)
            if name not in tools:
                raise ToolError("UnknownTool", f"no tool named {name}")
            result = tools[name](**args)
            content = result if isinstance(result, str) else json.dumps(result)
        except Exception as exc:  # report to the model, mark the span failed
            kind = getattr(exc, "kind", type(exc).__name__)
            ts.status = "error"
            ts.set_attribute("error.type", kind)
            ts.set_attribute("sentry.status.message", str(exc)[:200])
            content = json.dumps({"error": kind, "message": str(exc)[:300]})
        ts.set_attribute("gen_ai.tool.call.result", content[:4000])
    return name, content


def _loop(messages: List[Dict[str, Any]], specs: List[Dict[str, Any]], llm: Any,
          tools: Dict[str, Callable[..., Any]]) -> Tuple[str, int, int]:
    tot_in = tot_out = 0
    for _ in range(MAX_STEPS):
        c = _chat(messages, specs, llm)  # model span closes before tools run
        tot_in += c.input_tokens
        tot_out += c.output_tokens
        msg = {k: v for k, v in c.message.items() if v is not None}
        msg["role"] = "assistant"
        messages.append(msg)
        calls = msg.get("tool_calls") or []
        if not calls:
            return msg.get("content") or "", tot_in, tot_out
        for tc in calls:
            name, content = _tool(tc, tools)
            messages.append({"role": "tool", "tool_call_id": tc["id"], "name": name,
                             "content": content})
    return "", tot_in, tot_out  # step budget exhausted


def task_of(question: str) -> str:
    """Task class for par: questions of one class should cost about the same."""
    return "issue_search" if "issue" in question.lower() else "release_lookup"


def run(question: str, llm: Any, tools: Dict[str, Callable[..., Any]], release: str,
        conversation_id: str | None = None) -> str:
    system = PROMPTS[release]
    specs = tool_specs(release)
    messages: List[Dict[str, Any]] = [{"role": "system", "content": system},
                                      {"role": "user", "content": question}]
    sentry_sdk.new_trace()
    if conversation_id:
        sentry_sdk.ai.set_conversation_id(conversation_id)

    with sentry_sdk.start_span(name=f"invoke_agent {AGENT_NAME}", attributes={
        "sentry.op": "gen_ai.invoke_agent",
        "gen_ai.operation.name": "invoke_agent",
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.provider.name": llm.provider,
        "gen_ai.request.model": llm.model,
        "gen_ai.system_instructions": system,
        "gen_ai.tool.definitions": json.dumps(specs),
        "gen_ai.input.messages": _dump(messages),
        "repo_scout.prompt_version": release,
        "parline.task": task_of(question),
    }) as agent_span:
        try:
            answer, tot_in, tot_out = _loop(messages, specs, llm, tools)
        except Exception as exc:
            agent_span.status = "error"
            agent_span.set_attribute("error.type", type(exc).__name__)
            raise
        agent_span.set_attribute("gen_ai.output.messages", json.dumps(
            [{"role": "assistant", "parts": [{"type": "text", "content": answer}]}]))
        agent_span.set_attribute("gen_ai.usage.input_tokens", tot_in)
        agent_span.set_attribute("gen_ai.usage.output_tokens", tot_out)
        agent_span.set_attribute("gen_ai.usage.total_tokens", tot_in + tot_out)
    return answer
