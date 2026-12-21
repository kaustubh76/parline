"""Shared fixtures. This file is complete: it works before any module is implemented.

* Span builders produce the exact JSON shape ``before_send_span`` receives in SDK 3.x
  (``attributes`` dict, ids, timestamps, ``status``).
* ``Steps`` builds Step lists in time order with one line per step.
* ``CaptureTransport`` keeps every envelope in memory: integration tests read
  spans and issue events from it. Nothing leaves the machine.
"""

from __future__ import annotations

import itertools
import json
import os
from typing import Any

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from parline.config import ParlineConfig
from parline.types import Mark, Step

SNAPSHOT = os.path.join(os.path.dirname(__file__), "..", "src", "parline", "data", "snapshot.json")
_ids = itertools.count(1)


def _sid() -> str:
    return f"{next(_ids):016x}"


# ------------------------------------------------------------- span builders
def span(op: str, name: str, attrs: dict[str, Any] | None = None, *, trace_id: str = "a" * 32,
         parent: str | None = None, start: float = 0.0, end: float = 1.0,
         status: str = "ok") -> dict[str, Any]:
    a = {"sentry.op": op}
    a.update(attrs or {})
    return {"trace_id": trace_id, "span_id": _sid(), "parent_span_id": parent, "name": name,
            "status": status, "start_timestamp": start, "end_timestamp": end, "attributes": a}


def tool_span(tool: str, args: Any = None, result: Any = None, *, http: int | None = None,
              status: str = "ok", error_type: str | None = None, **kw: Any) -> dict[str, Any]:
    a: dict[str, Any] = {"gen_ai.tool.name": tool,
                         "gen_ai.tool.call.arguments": json.dumps(args or {}, sort_keys=True)}
    if result is not None:
        a["gen_ai.tool.call.result"] = result if isinstance(result, str) else json.dumps(result)
    if http is not None:
        a["http.response.status_code"] = http
    if error_type:
        a["error.type"] = error_type
    return span("gen_ai.execute_tool", f"execute_tool {tool}", a, status=status, **kw)


def chat_span(model: str = "qwen/qwen3.8-27b", tin: int = 1200, tout: int = 150, *,
              provider: str = "openrouter", text: str | None = "answer",
              tool_call: str | None = None, finish: str = "stop",
              billed: float | None = None, served_by: str | None = None,
              **kw: Any) -> dict[str, Any]:
    parts: list[dict[str, Any]] = []
    if text:
        parts.append({"type": "text", "content": text})
    if tool_call:
        parts.append({"type": "tool_call", "name": tool_call, "arguments": "{}"})
    a: dict[str, Any] = {
        "gen_ai.request.model": model, "gen_ai.response.model": model,
        "gen_ai.provider.name": provider,
        "gen_ai.usage.input_tokens": tin, "gen_ai.usage.output_tokens": tout,
        "gen_ai.output.messages": json.dumps([{"role": "assistant", "parts": parts}]),
        "gen_ai.response.finish_reasons": json.dumps([finish]),
    }
    if billed is not None:
        a["parline.billed_usd"] = billed
    if served_by:
        a["parline.served_by"] = served_by
    return span("gen_ai.chat", f"chat {model}", a, **kw)


def agent_span(agent: str = "repo-scout", task: str = "release_lookup", *,
               conversation: str | None = None, **kw: Any) -> dict[str, Any]:
    a = {"gen_ai.agent.name": agent, "parline.task": task}
    if conversation:
        a["gen_ai.conversation.id"] = conversation
    return span("gen_ai.invoke_agent", f"invoke_agent {agent}", a, **kw)


def run_spans(sequence: list[dict[str, Any]], agent: dict[str, Any]) -> list[dict[str, Any]]:
    """Give a child sequence one trace, increasing times, and the agent as parent.
    Returns children in end order followed by the agent span (the order the SDK delivers)."""
    t = 0.0
    for s in sequence:
        s["trace_id"] = agent["trace_id"]
        s["parent_span_id"] = agent["span_id"]
        s["start_timestamp"], s["end_timestamp"] = t, t + 0.5
        t += 1.0
    agent["start_timestamp"], agent["end_timestamp"] = 0.0, t
    return sequence + [agent]


# --------------------------------------------------------------- step lists
class Steps:
    """Fluent Step builder: ``Steps().chat(0.001).tool("x", "notfound").chat(0.001).done()``."""

    def __init__(self) -> None:
        self._steps: list[Step] = []
        self._t = 0.0

    def _next(self) -> tuple[float, float]:
        s = self._t
        self._t += 1.0
        return s, s + 0.5

    def chat(self, mid: float | None = 0.001, *, paid: float | None = None,
             outcome: str = "toolcall", tin: int = 1000, tout: int = 100) -> Steps:
        s, e = self._next()
        mark = None
        if mid is not None:
            mark = Mark("qwen/qwen3.8-27b", "2026-12-20T11:06:43Z", 24, mid, mid / 3, "Darkbloom",
                        "fp4", paid, "billed" if paid is not None else None)
        self._steps.append(Step("chat", "qwen/qwen3.8-27b", outcome, s, e, span_id=f"c{len(self._steps)}",
                                tokens_in=tin, tokens_out=tout, mark=mark))
        return self

    def tool(self, name: str, outcome: str = "ok", args: str = "", status: str = "ok") -> Steps:
        s, e = self._next()
        self._steps.append(Step("tool", name, outcome, s, e, span_id=f"t{len(self._steps)}",
                                status=status, args_key=args))
        return self

    def answer(self, mid: float | None = 0.001, **kw: Any) -> Steps:
        return self.chat(mid, outcome="answer", **kw)

    def done(self) -> list[Step]:
        return list(self._steps)


@pytest.fixture
def steps() -> type[Steps]:
    return Steps


# ---------------------------------------------------------------- transport
class CaptureTransport(Transport):
    def __init__(self, options: dict[str, Any] | None = None) -> None:
        super().__init__(options)
        self.envelopes: list[Any] = []

    def capture_envelope(self, envelope: Any) -> None:
        self.envelopes.append(envelope)

    # helpers -----------------------------------------------------------
    def items(self, kind: str) -> list[dict[str, Any]]:
        out = []
        for env in self.envelopes:
            for item in env.items:
                if item.headers.get("type") == kind:
                    payload = item.payload.json
                    if kind == "span" and isinstance(payload, dict) and "items" in payload:
                        out.extend(payload["items"])
                    else:
                        out.append(payload)
        return out

    def spans(self) -> list[dict[str, Any]]:
        return self.items("span")

    def events(self) -> list[dict[str, Any]]:
        return self.items("event")

    def flush(self, timeout: float, callback: Any = None) -> None:  # noqa: D401
        return None


@pytest.fixture
def cfg(tmp_path) -> ParlineConfig:
    """Default config with every file path under tmp_path and no live prices."""
    return ParlineConfig().for_tests(str(tmp_path))


@pytest.fixture
def sentry_capture():
    """Initialise Sentry with an in-memory transport. Yields (transport, init).

    Usage:
        transport, init = sentry_capture
        hook = Parline(cfg)
        init(hook)
        ... emit spans through the SDK ...
        sentry_sdk.flush()
        transport.spans()
    """
    transport = CaptureTransport()

    def init(hook: Any, **kw: Any) -> None:
        sentry_sdk.init(dsn="https://k@o0.ingest.sentry.io/0", transport=transport,
                        traces_sample_rate=1.0, before_send_span=hook, release=kw.pop("release", "repo-scout@v1"),
                        environment="test", **kw)

    yield transport, init
    sentry_sdk.flush()
    sentry_sdk.init(dsn=None)
