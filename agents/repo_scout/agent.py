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
"""

from __future__ import annotations

from dataclasses import dataclass

from .questions import Question


@dataclass
class RunResult:
    answer: str | None
    steps: int
    trace_id: str
    error: str | None = None


class RepoScout:
    def __init__(self, release: str, llm: object, tools: object, max_steps: int = 8,
                 conversation_id: str | None = None) -> None:
        raise NotImplementedError

    def run(self, q: Question) -> RunResult:
        raise NotImplementedError

    def run_many(self, qs: list[Question]) -> list[RunResult]:
        """Sequential. Catch per-run exceptions so one crash does not end a collection."""
        raise NotImplementedError
