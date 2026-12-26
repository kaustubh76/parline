"""Named failure shapes and the path verdict (spec 6.4).

A motif must be explainable in one sentence to someone reading a Sentry
issue. If you cannot write that sentence, it is not a motif:

    crash                  the agent or its last model call failed
    silent_end             the run ended without a word to the user
    budget_exhausted       the step budget ran out (or the answer was cut off)
    answered_without_data  it answered although every tool call failed
    ungrounded_answer      it answered without a successful call to an evidence tool
    retry_loop             it called one tool 3+ times in a row, nearly always failing
    arg_guessing           it tried one failing tool with different arguments
    same_args_retry        it re-sent a call that had already failed, unchanged
    oscillation            it alternated between two calls, back and forth
    dead_tool              a tool it called twice or more never succeeded

A run that ends by handing off to another agent (terminal ``handoff``) has no
ending motif: the next agent's run answers for the outcome.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from .. import conventions as C
from ..types import PathResult, Step
from .classify import status_ok
from .signature import build_signature, ordered, path_id, terminal_of


def _failed(step: Step) -> bool:
    return step.outcome in C.FAILED_OUTCOMES


def detect_motifs(steps: Sequence[Step], signature: str,
                  evidence_tools: Iterable[str] | None = None,
                  agent_status: str = "ok") -> tuple[str, ...]:
    """All motifs present, de-duplicated, most severe first (broken before degraded).

    retry_loop      ≥3 consecutive calls of one tool with ≥ n−1 failures
    arg_guessing    one tool failed with ≥2 distinct non-empty args_keys
    same_args_retry a (tool, args_key) re-sent after it failed (args_key non-empty)
    oscillation     signature contains "|"
    dead_tool       a tool called ≥2 times, never ok
    crash           terminal crash, or agent_status not ok
    silent_end      terminal silent
    budget_exhausted terminal toolcall/truncated
    answered_without_data terminal answer, ≥1 tool call, none ok
    ungrounded_answer terminal answer, evidence_tools non-empty, none of them ok
    """
    seq = ordered(steps)
    calls = [s for s in seq if s.kind in ("tool", "agent")]   # the path, minus model turns
    tools = [s for s in calls if s.kind == "tool"]
    terminal = terminal_of(seq)
    evidence = set(evidence_tools or ())
    found: set[str] = set()

    # ------------------------------------------------------------ broken
    if terminal == "crash" or not status_ok(agent_status):
        found.add("crash")
    if terminal == "silent":
        found.add("silent_end")
    if terminal in ("budget", "toolcall", "truncated"):
        found.add("budget_exhausted")
    if terminal == "answer":
        if tools and not any(s.outcome == "ok" for s in tools):
            found.add("answered_without_data")
        if evidence and not any(s.name in evidence and s.outcome == "ok" for s in tools):
            found.add("ungrounded_answer")

    # ---------------------------------------------------------- degraded
    if _has_retry_loop(calls):
        found.add("retry_loop")
    failed_args: dict[str, set[str]] = defaultdict(set)
    failed_calls: set[tuple[str, str]] = set()
    for s in tools:
        key = (s.name, s.args_key)
        if s.args_key and key in failed_calls:
            found.add("same_args_retry")
        if _failed(s) and s.args_key:
            failed_args[s.name].add(s.args_key)
            failed_calls.add(key)
    if any(len(v) >= 2 for v in failed_args.values()):
        found.add("arg_guessing")
    if "|" in signature:
        found.add("oscillation")
    if dead_tools(tools):
        found.add("dead_tool")

    order = C.BROKEN_MOTIFS + C.DEGRADED_MOTIFS
    return tuple(m for m in order if m in found)


def _has_retry_loop(calls: Sequence[Step]) -> bool:
    """≥3 consecutive calls to one tool, of which at least n−1 failed."""
    i = 0
    while i < len(calls):
        j = i
        while j < len(calls) and calls[j].kind == calls[i].kind and calls[j].name == calls[i].name:
            j += 1
        run = calls[i:j]
        if calls[i].kind == "tool" and len(run) >= 3 and sum(map(_failed, run)) >= len(run) - 1:
            return True
        i = j
    return False


def dead_tools(steps: Sequence[Step]) -> tuple[str, ...]:
    """Sorted names of tools called ≥2 times with no ok outcome."""
    count: dict[str, int] = defaultdict(int)
    ok: set[str] = set()
    for s in steps:
        if s.kind != "tool":
            continue
        count[s.name] += 1
        if s.outcome == "ok":
            ok.add(s.name)
    return tuple(sorted(name for name, n in count.items() if n >= 2 and name not in ok))


def verdict(motifs: Sequence[str]) -> str:
    """broken if any BROKEN_MOTIFS, else degraded if any DEGRADED_MOTIFS, else healthy."""
    if any(m in C.BROKEN_MOTIFS for m in motifs):
        return "broken"
    if any(m in C.DEGRADED_MOTIFS for m in motifs):
        return "degraded"
    return "healthy"


def analyse(agent: str, steps: Sequence[Step], evidence_tools: Iterable[str] | None = None,
            agent_status: str = "ok") -> PathResult:
    """Full path result for one run: signature, id, motifs, verdict, counts.

    hidden_failures = tool steps with a failed outcome whose span status is ok/unset.
    """
    seq = ordered(steps)
    signature = build_signature(seq)
    motifs = detect_motifs(seq, signature, evidence_tools, agent_status)
    tools = [s for s in seq if s.kind == "tool"]
    failed = [s for s in tools if _failed(s)]
    v = verdict(motifs)
    return PathResult(
        path_id=path_id(agent, signature),
        signature=signature,
        verdict="broken" if v == "broken" else "degraded" if v == "degraded" else "healthy",
        motifs=motifs,
        terminal=terminal_of(seq),
        tool_calls=len(tools),
        failed_tool_calls=len(failed),
        hidden_failures=sum(1 for s in failed if status_ok(s.status)),
        dead_tools=dead_tools(tools),
    )
