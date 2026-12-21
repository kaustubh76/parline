"""Behavioural motifs: named, explainable shapes in a path.

A motif is what turns a path into an *issue*. Healthy paths are only recorded
as span attributes (queryable in Explore); paths that contain a motif are also
captured as Sentry issues, fingerprinted by path, so Sentry's own grouping,
first-seen release, regression and alerting machinery applies to agent
behaviour the same way it applies to exceptions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set

from .classify import FAILED, OK
from .signature import Step

# severity order: broken > degraded > healthy
BROKEN = {"crash", "silent_end", "budget_exhausted", "answered_without_data", "ungrounded_answer"}
DEGRADED = {"retry_loop", "same_args_retry", "arg_guessing", "oscillation", "dead_tool"}


@dataclass
class Analysis:
    motifs: List[str] = field(default_factory=list)
    dead_tools: List[str] = field(default_factory=list)
    tool_calls: int = 0
    failed_tool_calls: int = 0
    wasted_tool_calls: int = 0
    tokens_total: int = 0
    tokens_wasted: int = 0
    terminal: str = ""

    @property
    def verdict(self) -> str:
        if any(m in BROKEN for m in self.motifs):
            return "broken"
        if any(m in DEGRADED for m in self.motifs):
            return "degraded"
        return "healthy"


def analyse(steps: List[Step], signature: str,
            evidence_tools: Optional[Iterable[str]] = None) -> Analysis:
    ordered = sorted(steps, key=lambda s: (s.start, s.end))
    tools = [s for s in ordered if s.kind in ("tool", "agent")]
    chats = [s for s in ordered if s.kind == "chat"]
    a = Analysis()
    a.tool_calls = len(tools)
    a.failed_tool_calls = sum(1 for s in tools if s.outcome in FAILED or s.outcome == "broken")
    a.tokens_total = sum(s.tokens for s in ordered if s.kind == "chat")
    a.terminal = chats[-1].outcome if chats else "nomodel"
    found: List[str] = []

    # 1. retry loop: >=3 consecutive calls of one tool with a failure before each retry
    run_tool, run_len, run_failed = None, 0, 0
    for s in tools + [None]:  # sentinel flushes the last run
        if s is not None and s.name == run_tool:
            run_len += 1
            run_failed += s.outcome in FAILED
            continue
        if run_tool is not None and run_len >= 3 and run_failed >= run_len - 1:
            found.append("retry_loop")
        if s is not None:
            run_tool, run_len, run_failed = s.name, 1, int(s.outcome in FAILED)

    # 2. same arguments re-sent after the identical call already failed
    failed_calls: Set[tuple] = set()
    for s in tools:
        key = (s.name, s.args_key)
        if s.args_key and key in failed_calls:
            found.append("same_args_retry")
            break
        if s.outcome in FAILED:
            failed_calls.add(key)

    # 2b. argument guessing: one tool failed >=2 times with *different* args
    #     (the agent is guessing identifiers instead of looking them up)
    guessed: Dict[str, Set[str]] = {}
    for s in tools:
        if s.outcome in FAILED and s.args_key:
            guessed.setdefault(s.name, set()).add(s.args_key)
    if any(len(v) >= 2 for v in guessed.values()):
        found.append("arg_guessing")

    # 3. oscillation: the signature folded an A|B cycle
    if "|" in signature:
        found.append("oscillation")

    # 4. dead tool: called >=2 times in this run, never succeeded
    by_tool: Dict[str, List[str]] = {}
    for s in tools:
        by_tool.setdefault(s.name, []).append(s.outcome)
    a.dead_tools = sorted(t for t, outs in by_tool.items()
                          if len(outs) >= 2 and all(o in FAILED for o in outs))
    if a.dead_tools:
        found.append("dead_tool")

    # 5. terminal shapes
    term = a.terminal
    if term == "crash":
        found.append("crash")
    elif term == "silent":
        found.append("silent_end")
    elif term in ("toolcall", "truncated"):
        found.append("budget_exhausted")
    elif term == "answer":
        if tools and not any(s.outcome == OK for s in tools):
            found.append("answered_without_data")
        elif evidence_tools is not None:
            ev = set(evidence_tools)
            if ev and not any(s.name in ev and s.outcome == OK for s in tools):
                found.append("ungrounded_answer")

    # Waste accounting: a model turn is "wasted" when it sits between a failed
    # call and another call to the same tool (it only decided to retry).
    for i, s in enumerate(tools[:-1]):
        nxt = tools[i + 1]
        if s.outcome in FAILED and nxt.name == s.name:
            a.wasted_tool_calls += 1
            for c in chats:
                if s.end <= c.start and c.end <= nxt.start + 1e-6:
                    a.tokens_wasted += c.tokens

    # de-dup, stable order
    seen: Set[str] = set()
    uniq = [m for m in found if not (m in seen or seen.add(m))]
    # most severe first, so the issue title names what actually went wrong
    a.motifs = [m for m in uniq if m in BROKEN] + [m for m in uniq if m not in BROKEN]
    return a
