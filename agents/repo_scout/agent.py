"""The agent loop. One question = one ``gen_ai.invoke_agent`` span = one Parline run.

    with sentry_sdk.new_trace():                     # one trace per run, always
        span(op="gen_ai.invoke_agent", name="invoke_agent repo-scout")
          attrs: gen_ai.agent.name=repo-scout, parline.task=<task>,
                 gen_ai.conversation.id=<session id>
          loop ≤ 8 steps:
              chat → if tool_calls: run each (tools.call) and append results
                   → else: final answer, stop
          on exception: span status error, sentry_sdk.capture_exception, re-raise

Step budget exhaustion ends the run with the last chat having tool calls
(terminal ``budget``), which Parline counts as failed. Do not add a forced
"final answer" turn: that would hide the failure we are measuring.

Nothing in here knows about Parline's internals: the agent emits standard
``gen_ai.*`` spans plus the one ``parline.task`` label, and the hook passed to
``sentry_sdk.init`` does the rest. That separation is the point.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import sentry_sdk
from sentry_sdk.ai.utils import set_conversation_id

from parline import conventions as C

from . import net
from .llm import MAX_TOKENS, TEMPERATURE, ChatResult, LLMError
from .prompts import prompt_for
from .questions import Question

log = logging.getLogger("repo_scout")

AGENT_NAME = "repo-scout"
MAX_STEPS = 8
_MAX_MESSAGES_ATTR = 16_000          # chars of message JSON recorded on a span

# Standard gen_ai attributes not read by Parline (so not in parline.conventions).
ATTR_OPERATION = "gen_ai.operation.name"
ATTR_INPUT_MESSAGES = "gen_ai.input.messages"
ATTR_SYSTEM = "gen_ai.system_instructions"
ATTR_TOOL_DEFS = "gen_ai.tool.definitions"
ATTR_TEMPERATURE = "gen_ai.request.temperature"
ATTR_MAX_TOKENS = "gen_ai.request.max_tokens"
ATTR_RESPONSE_ID = "gen_ai.response.id"
ATTR_TOTAL_TOKENS = "gen_ai.usage.total_tokens"
ATTR_RELEASE = "repo_scout.release"
ATTR_QUESTION = "repo_scout.question_id"
ATTR_CORRECT = "repo_scout.correct"


class ChatModel(Protocol):
    model: str
    provider: str

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult: ...


class Toolbox(Protocol):
    def schemas(self) -> list[dict[str, Any]]: ...
    def call(self, name: str, arguments: dict[str, Any]) -> str: ...


Grader = Callable[[Question, str], "bool | None"]


@dataclass
class RunResult:
    answer: str | None
    steps: int
    trace_id: str
    error: str | None = None
    correct: bool | None = None


def to_parts(msg: dict[str, Any]) -> dict[str, Any]:
    """OpenAI chat message → Sentry ``{role, parts}`` message."""
    role = msg.get("role", "assistant")
    parts: list[dict[str, Any]] = []
    content = msg.get("content")
    if content:
        if role == "tool":
            parts.append({"type": "tool_call_response", "id": msg.get("tool_call_id"),
                          "result": content})
        else:
            parts.append({"type": "text", "content": content})
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        parts.append({"type": "tool_call", "id": tc.get("id"), "name": fn.get("name"),
                      "arguments": fn.get("arguments")})
    return {"role": role, "parts": parts}


def _dump(messages: list[dict[str, Any]]) -> str:
    """Conversation so far (system prompt excluded: it has its own attribute), size-capped
    from the front so the newest turns survive."""
    parts = [to_parts(m) for m in messages if m.get("role") != "system"]
    text = json.dumps(parts)
    while len(text) > _MAX_MESSAGES_ATTR and len(parts) > 1:
        parts.pop(0)
        text = json.dumps(parts)
    return text[:_MAX_MESSAGES_ATTR]


class RepoScout:
    def __init__(self, release: str, llm: ChatModel, tools: Toolbox, max_steps: int = MAX_STEPS,
                 conversation_id: str | None = None, grader: Grader | None = None) -> None:
        self.release = release
        self.system = prompt_for(release)
        self.llm = llm
        self.tools = tools
        self.max_steps = max_steps
        self.conversation_id = conversation_id
        self.grader = grader
        self.last_trace_id = ""            # set as soon as a run's trace exists, even if it fails

    # ------------------------------------------------------------------ run
    def run(self, q: Question) -> RunResult:
        sentry_sdk.new_trace()
        if self.conversation_id:
            set_conversation_id(self.conversation_id)
        specs = self.tools.schemas()
        messages: list[dict[str, Any]] = [{"role": "system", "content": self.system},
                                          {"role": "user", "content": q.text}]
        with sentry_sdk.start_span(name=f"invoke_agent {AGENT_NAME}", attributes={
            C.IN_OP: C.OP_AGENT, ATTR_OPERATION: "invoke_agent", C.IN_AGENT_NAME: AGENT_NAME,
            C.A_TASK: q.task, C.IN_PROVIDER: self.llm.provider,
            C.IN_REQUEST_MODEL: self.llm.model, ATTR_SYSTEM: self.system,
            ATTR_TOOL_DEFS: json.dumps(specs), ATTR_INPUT_MESSAGES: _dump(messages),
            ATTR_RELEASE: self.release, ATTR_QUESTION: q.qid,
        }) as agent_span:
            trace_id = self.last_trace_id = agent_span.trace_id
            try:
                answer, steps = self._loop(messages, specs)
            except Exception as exc:
                agent_span.status = "error"
                agent_span.set_attribute(C.IN_ERROR_TYPE, getattr(exc, "kind", type(exc).__name__))
                sentry_sdk.capture_exception(exc)
                raise
            correct = self.grader(q, answer) if (self.grader and answer is not None) else None
            if correct is not None:
                agent_span.set_attribute(ATTR_CORRECT, correct)
            agent_span.set_attribute(C.IN_OUTPUT_MESSAGES, json.dumps(
                [{"role": "assistant", "parts": [{"type": "text", "content": answer or ""}]}]))
        return RunResult(answer=answer, steps=steps, trace_id=trace_id, correct=correct)

    def run_many(self, qs: list[Question]) -> list[RunResult]:
        """Sequential. Catch per-run exceptions so one crash does not end a collection."""
        results = []
        for q in qs:
            self.last_trace_id = ""
            try:
                results.append(self.run(q))
            except Exception as exc:          # provider outage etc.: keep going, keep it labelled
                log.info("run %s failed: %s", q.qid, exc)
                kind = getattr(exc, "kind", type(exc).__name__)
                results.append(RunResult(answer=None, steps=0, trace_id=self.last_trace_id,
                                         error=f"{kind}: {exc}"))
        return results

    # ----------------------------------------------------------------- loop
    def _loop(self, messages: list[dict[str, Any]],
              specs: list[dict[str, Any]]) -> tuple[str | None, int]:
        for step in range(1, self.max_steps + 1):
            result = self._chat(messages, specs)
            assistant: dict[str, Any] = {"role": "assistant", "content": result.content}
            if result.tool_calls:
                assistant["tool_calls"] = result.tool_calls
            messages.append(assistant)
            if not result.tool_calls:
                return result.content, step
            for tc in result.tool_calls:
                fn = tc.get("function") or {}
                name = str(fn.get("name") or "")
                raw = fn.get("arguments") or "{}"
                try:
                    # an object is used as is (some servers skip the JSON string)
                    arguments = raw if isinstance(raw, dict) else json.loads(raw)
                    if not isinstance(arguments, dict):
                        raise ValueError("arguments must be a JSON object")
                except (ValueError, TypeError) as exc:
                    arguments = {"__invalid__": str(exc)}
                content = self.tools.call(name, arguments)
                messages.append({"role": "tool", "tool_call_id": tc.get("id"), "content": content})
        return None, self.max_steps                  # budget exhausted: no forced final turn

    def _chat(self, messages: list[dict[str, Any]], specs: list[dict[str, Any]]) -> ChatResult:
        with sentry_sdk.start_span(name=f"chat {self.llm.model}", attributes={
            C.IN_OP: "gen_ai.chat", ATTR_OPERATION: "chat", C.IN_AGENT_NAME: AGENT_NAME,
            C.IN_PROVIDER: self.llm.provider, C.IN_REQUEST_MODEL: self.llm.model,
            ATTR_TEMPERATURE: TEMPERATURE, ATTR_MAX_TOKENS: MAX_TOKENS,
            ATTR_INPUT_MESSAGES: _dump(messages),
        }) as span:
            try:
                r = self.llm.chat(messages, specs)
            except LLMError as exc:
                span.status = "error"
                span.set_attribute(C.IN_ERROR_TYPE, exc.kind)
                raise
            span.set_attribute(C.IN_RESPONSE_MODEL, r.model)
            if r.response_id:
                span.set_attribute(ATTR_RESPONSE_ID, r.response_id)
            span.set_attribute(C.IN_FINISH_REASONS, json.dumps([r.finish_reason]))
            message = {"role": "assistant", "content": r.content, "tool_calls": r.tool_calls}
            span.set_attribute(C.IN_OUTPUT_MESSAGES, json.dumps([to_parts(message)]))
            span.set_attribute(C.IN_TOKENS_IN, r.tokens_in)
            span.set_attribute(C.IN_TOKENS_OUT, r.tokens_out)
            span.set_attribute(ATTR_TOTAL_TOKENS, r.tokens_in + r.tokens_out)
            if r.billed_usd is not None:
                span.set_attribute(C.IN_BILLED_USD, r.billed_usd)
            if r.served_by:
                span.set_attribute(C.IN_SERVED_BY, r.served_by)
            if r.connect_retries:
                span.set_attribute(net.ATTR_CONNECT_RETRIES, r.connect_retries)
            if r.refusals_waited:
                span.set_attribute(net.ATTR_REFUSALS_WAITED, r.refusals_waited)
        return r
