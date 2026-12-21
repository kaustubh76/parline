"""Pathprint: trajectory fingerprints and path issues for Sentry Agent Tracing.

Plug in with one line::

    sentry_sdk.init(..., before_send_span=Pathprint(evidence={"repo-scout": {...}}))

How it works. With sentry-sdk 3.x every span is streamed when it ends, and
``before_send_span`` sees each one on its way out. Model and tool spans end
before the ``gen_ai.invoke_agent`` span that contains them, so Pathprint
buffers them, and when the agent span itself ends it:

1. classifies every tool step semantically (``pathprint.outcome`` on the tool span),
2. builds a canonical path signature and a short id (``pp_<hash>``),
3. detects motifs (retry loop, dead tool, answered without data, ...),
4. writes all of it onto the agent span as attributes (group/filter in Explore),
5. for paths with a motif, captures a Sentry *issue* fingerprinted by the path,
   linked to the same trace, so Sentry groups recurring bad behaviour, records
   the release it first appeared in, and can alert on it.

Works for manual instrumentation and for any integration that emits standard
``gen_ai.*`` spans (OpenAI Agents, LangGraph, Pydantic AI, ...), because it
only reads the span conventions, never the agent code.
"""

from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

import sentry_sdk

from .classify import FAILED, ToolClassifier, classify_tool, final_outcome
from .motifs import Analysis, analyse
from .signature import Step, build_signature, path_id

CHAT_OPS = {"gen_ai.chat", "gen_ai.generate_content", "gen_ai.text_completion"}
TOOL_OP = "gen_ai.execute_tool"
AGENT_OP = "gen_ai.invoke_agent"

HEADLINE = {
    "crash": "agent crashed",
    "silent_end": "agent ended without an answer",
    "budget_exhausted": "agent ran out of steps",
    "answered_without_data": "answered although every tool call failed",
    "ungrounded_answer": "answered without calling an evidence tool",
    "retry_loop": "retry loop",
    "same_args_retry": "re-sent a call that had already failed",
    "arg_guessing": "guessed tool arguments instead of looking them up",
    "oscillation": "oscillating between two tools",
    "dead_tool": "tool never succeeded",
}


def _canon_args(raw: Any) -> str:
    if raw is None:
        return ""
    try:
        val = json.loads(raw) if isinstance(raw, str) else raw
        return json.dumps(val, sort_keys=True, separators=(",", ":"))[:300]
    except (ValueError, TypeError):
        return str(raw)[:300]


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


class Pathprint:
    def __init__(
        self,
        evidence: Optional[Mapping[str, Iterable[str]]] = None,
        classifiers: Optional[Dict[str, ToolClassifier]] = None,
        capture_issues: bool = True,
        issue_verdicts: Iterable[str] = ("broken", "degraded"),
        local_log: Optional[str] = None,
        chain: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = None,
        max_traces: int = 2000,
    ) -> None:
        """
        evidence: per agent name, the tools whose successful result must back a
            final answer (e.g. a release question must hit the releases API,
            not the README). Enables the ``ungrounded_answer`` motif.
        classifiers: per tool name, ``fn(tool, parsed_result, attrs) -> outcome|None``
            to override the generic rules for domain-specific "empty" results.
        local_log: optional JSONL path; one line per agent run (used by the
            offline diff and for tests).
        chain: an existing before_send_span to run after Pathprint.
        """
        self.evidence = {k: set(v) for k, v in (evidence or {}).items()}
        self.classifiers = classifiers or {}
        self.capture_issues = capture_issues
        self.issue_verdicts = set(issue_verdicts)
        self.local_log = local_log
        self.chain = chain
        self.max_traces = max_traces
        self._lock = threading.RLock()
        self._local = threading.local()
        # trace_id -> {"parents": {span_id: parent_id}, "steps": [(Step, parent_id)]}
        self._traces: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self.runs: List[Dict[str, Any]] = []  # last runs, handy in tests/demos

    # ------------------------------------------------------------------ hook
    def __call__(self, span: Dict[str, Any], hint: Dict[str, Any]) -> Dict[str, Any]:
        if getattr(self._local, "busy", False):
            return span  # a span ended while we were handling another: leave it alone
        self._local.busy = True
        try:
            self._observe(span)
        except Exception:  # never break the user's telemetry
            pass
        finally:
            self._local.busy = False
        if self.chain is not None:
            return self.chain(span, hint)
        return span

    # ------------------------------------------------- extension points
    def _on_chat(self, span: Dict[str, Any], attrs: Dict[str, Any], step: Step) -> None:
        """Called for every model span before it is sent (attrs may be edited)."""

    def _on_run(self, span: Dict[str, Any], attrs: Dict[str, Any], agent: str,
                steps: List[Step], analysis: Analysis, record: Dict[str, Any]) -> None:
        """Called when an agent span ends, before it is sent and logged."""

    # -------------------------------------------------------------- internal
    def _bucket(self, trace_id: str) -> Dict[str, Any]:
        b = self._traces.get(trace_id)
        if b is None:
            b = {"parents": {}, "steps": [], "seen": time.time()}
            self._traces[trace_id] = b
            while len(self._traces) > self.max_traces:
                self._traces.popitem(last=False)
        else:
            self._traces.move_to_end(trace_id)
        return b

    def _observe(self, span: Dict[str, Any]) -> None:
        attrs: Dict[str, Any] = span.setdefault("attributes", {})
        op = attrs.get("sentry.op") or ""
        trace_id = span.get("trace_id") or ""
        sid = span.get("span_id") or ""
        parent = span.get("parent_span_id")
        status = span.get("status")
        start = float(span.get("start_timestamp") or 0)
        end = float(span.get("end_timestamp") or start)

        chat_step = None
        if op in CHAT_OPS:  # priced outside the lock: extensions may do slow work
            chat_step = Step(
                kind="chat", name=str(attrs.get("gen_ai.response.model")
                                      or attrs.get("gen_ai.request.model") or "model"),
                outcome=final_outcome(attrs, status), start=start, end=end, span_id=sid,
                tokens_in=_int(attrs.get("gen_ai.usage.input_tokens")),
                tokens_out=_int(attrs.get("gen_ai.usage.output_tokens")),
            )
            self._on_chat(span, attrs, chat_step)

        with self._lock:
            b = self._bucket(trace_id)
            b["parents"][sid] = parent

            if op == TOOL_OP:
                outcome = classify_tool(attrs, status, self.classifiers)
                attrs["pathprint.outcome"] = outcome
                attrs["pathprint.failed"] = outcome in FAILED
                b["steps"].append((Step(
                    kind="tool", name=str(attrs.get("gen_ai.tool.name") or "unknown"),
                    outcome=outcome, start=start, end=end, span_id=sid,
                    status=str(status or "ok"),
                    args_key=_canon_args(attrs.get("gen_ai.tool.call.arguments")
                                         or attrs.get("gen_ai.tool.input")),
                ), parent))
                return

            if op in CHAT_OPS:
                b["steps"].append((chat_step, parent))
                return

            if op != AGENT_OP:
                return

            # The agent span ended: claim every buffered step whose nearest
            # agent ancestor is this span.
            mine: List[Step] = []
            rest: List[Tuple[Step, Optional[str]]] = []
            for step, p in b["steps"]:
                if self._owner(b, p, sid):
                    mine.append(step)
                else:
                    rest.append((step, p))
            b["steps"] = rest
            b.setdefault("agents", set()).add(sid)

        agent = str(attrs.get("gen_ai.agent.name") or span.get("name") or "agent")
        record = self._finish(span, attrs, agent, mine, status, start, end)

        # A sub-agent becomes one step of its parent agent's path.
        if parent:
            with self._lock:
                b = self._bucket(trace_id)
                sub_outcome = {"healthy": "ok", "degraded": "degraded"}.get(record["verdict"], "error")
                b["steps"].append((Step(kind="agent", name=agent, outcome=sub_outcome,
                                        start=start, end=end, span_id=sid), parent))

    def _owner(self, b: Dict[str, Any], parent: Optional[str], agent_sid: str) -> bool:
        agents = b.get("agents", set())
        hops = 0
        while parent and hops < 64:
            if parent == agent_sid:
                return True
            if parent in agents:  # belongs to an inner agent already closed
                return False
            parent = b["parents"].get(parent)
            hops += 1
        return False

    def _finish(self, span: Dict[str, Any], attrs: Dict[str, Any], agent: str,
                steps: List[Step], status: Optional[str], start: float, end: float) -> Dict[str, Any]:
        signature = build_signature(steps)
        pid = path_id(agent, signature)
        a: Analysis = analyse(steps, signature, self.evidence.get(agent))
        if status and status not in ("ok", "unset") and "crash" not in a.motifs:
            a.motifs.insert(0, "crash")

        attrs.update({
            "pathprint.id": pid,
            "pathprint.signature": signature,
            "pathprint.verdict": a.verdict,
            "pathprint.motifs": ",".join(a.motifs) or "none",
            "pathprint.steps": len([s for s in steps if s.kind != "chat"]),
            "pathprint.model_calls": len([s for s in steps if s.kind == "chat"]),
            "pathprint.tool_calls": a.tool_calls,
            "pathprint.failed_tool_calls": a.failed_tool_calls,
            "pathprint.wasted_tool_calls": a.wasted_tool_calls,
            "pathprint.hidden_tool_failures": sum(
                1 for s in steps if s.kind == "tool" and s.outcome in FAILED
                and s.status in ("ok", "unset")),
            "pathprint.tokens.total": a.tokens_total,
            "pathprint.tokens.wasted": a.tokens_wasted,
        })
        if a.dead_tools:
            attrs["pathprint.dead_tools"] = ",".join(a.dead_tools)

        client = sentry_sdk.get_client()
        opts = client.options if client.is_active() else {}
        record = {
            "ts": end, "duration_s": round(end - start, 3),
            "release": opts.get("release"), "environment": opts.get("environment"),
            "agent": agent, "id": pid, "signature": signature, "verdict": a.verdict,
            "motifs": a.motifs, "tool_calls": a.tool_calls,
            "failed_tool_calls": a.failed_tool_calls, "wasted_tool_calls": a.wasted_tool_calls,
            # what Sentry's Tool Errors widget counts: tool spans with error status
            "sentry_tool_errors": sum(1 for s in steps if s.kind == "tool"
                                      and s.status not in ("ok", "unset")),
            "tokens_total": a.tokens_total, "tokens_wasted": a.tokens_wasted,
            "trace_id": span.get("trace_id"), "span_id": span.get("span_id"),
            "conversation_id": attrs.get("gen_ai.conversation.id"),
        }
        self._on_run(span, attrs, agent, steps, a, record)
        self.runs.append(record)
        del self.runs[:-500]
        if self.local_log:
            with self._lock, open(self.local_log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")

        if self.capture_issues and a.verdict in self.issue_verdicts and a.motifs:
            self._capture_issue(span, agent, pid, signature, a, steps, record)
        return record

    def _capture_issue(self, span: Dict[str, Any], agent: str, pid: str, signature: str,
                       a: Analysis, steps: List[Step], record: Dict[str, Any]) -> None:
        head = a.motifs[0]
        title = f"[{agent}] {HEADLINE.get(head, head)}"
        table = [
            {"#": i + 1, "step": s.token, "kind": s.kind,
             "ms": round((s.end - s.start) * 1000), "tokens": s.tokens or None}
            for i, s in enumerate(sorted(steps, key=lambda s: (s.start, s.end)))
        ]
        event = {
            "level": "error" if a.verdict == "broken" else "warning",
            "logger": "pathprint",
            "message": f"{title}: {signature}",
            "fingerprint": ["pathprint", agent, pid],
            "tags": {
                "pathprint.id": pid,
                "pathprint.verdict": a.verdict,
                "pathprint.motif": head,
                "gen_ai.agent.name": agent,
            },
            "contexts": {
                "trace": {"trace_id": span.get("trace_id"), "span_id": span.get("span_id"),
                          "op": AGENT_OP},
                "pathprint": {
                    "path_id": pid, "signature": signature, "motifs": a.motifs,
                    "verdict": a.verdict, "dead_tools": a.dead_tools,
                    "tool_calls": a.tool_calls, "failed_tool_calls": a.failed_tool_calls,
                    "wasted_tool_calls": a.wasted_tool_calls,
                    "tokens_total": a.tokens_total, "tokens_wasted": a.tokens_wasted,
                    "conversation_id": record.get("conversation_id"),
                },
                "pathprint_steps": {str(r["#"]): f'{r["step"]} ({r["ms"]} ms'
                                    + (f', {r["tokens"]} tok)' if r["tokens"] else ")")
                                    for r in table},
            },
            "extra": {"steps": table},
        }
        conv = record.get("conversation_id")
        if conv:
            event["tags"]["conversation_id"] = str(conv)
        sentry_sdk.capture_event(event)
