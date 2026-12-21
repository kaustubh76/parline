"""Named failure shapes and the path verdict (spec 6.4).

A motif must be explainable in one sentence to someone reading a Sentry
issue. If you cannot write that sentence, it is not a motif.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ..types import PathResult, Step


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
    raise NotImplementedError("motifs.detect_motifs: spec 6.4")


def dead_tools(steps: Sequence[Step]) -> tuple[str, ...]:
    """Sorted names of tools called ≥2 times with no ok outcome."""
    raise NotImplementedError("motifs.dead_tools")


def verdict(motifs: Sequence[str]) -> str:
    """broken if any BROKEN_MOTIFS, else degraded if any DEGRADED_MOTIFS, else healthy."""
    raise NotImplementedError("motifs.verdict")


def analyse(agent: str, steps: Sequence[Step], evidence_tools: Iterable[str] | None = None,
            agent_status: str = "ok") -> PathResult:
    """Full path result for one run: signature, id, motifs, verdict, counts.

    hidden_failures = tool steps with a failed outcome whose span status is ok/unset.
    """
    raise NotImplementedError("motifs.analyse")
