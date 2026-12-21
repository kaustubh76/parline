"""Canonical, low-cardinality path signature of a run (spec 6.3).

Stability matters more than detail: the same behaviour must give the same
string, so a 7-call loop and a 40-call loop group together. Cardinality is the
enemy: every distinct signature is a distinct value in Explore.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..types import Step


def bucket(n: int) -> str:
    """Count bucket: 1 → "1", 2 → "2", 3–5 → "3-5", ≥6 → "6+"."""
    raise NotImplementedError("signature.bucket")


def step_token(step: Step) -> str:
    """``name:outcome`` for tools; ``agent[name]:outcome`` for sub-agents."""
    raise NotImplementedError("signature.step_token")


def run_length(tokens: Sequence[str]) -> list[tuple[str, int]]:
    """Collapse consecutive equal tokens: [a,a,b] → [(a,2),(b,1)]."""
    raise NotImplementedError("signature.run_length")


def fold_cycles(runs: Sequence[tuple[str, int]]) -> list[str]:
    """Render runs, folding A,B,A,B,… (each of length 1, ≥2 repetitions) to ``(A|B)x{bucket}``.

    Runs of length > 1 render as ``token`` (n == 1) or ``token x{bucket}`` written
    ``{token}x{bucket(n)}``. Example: [(a,1),(b,1),(a,1),(b,1),(a,1),(b,1)] → ["(a|b)x3-5"].
    """
    raise NotImplementedError("signature.fold_cycles")


def terminal_of(steps: Sequence[Step]) -> str:
    """Terminal token from the last chat step by start time: ``toolcall`` → ``budget``;
    no chat steps → ``nomodel``."""
    raise NotImplementedError("signature.terminal_of")


def build_signature(steps: Sequence[Step]) -> str:
    """Order by (start, end); tool and agent steps become tokens; RLE; fold;
    append ``=>{terminal}``;
    join with `` > ``. Only a terminal → just ``=>answer`` etc."""
    raise NotImplementedError("signature.build_signature")


def path_id(agent: str, signature: str) -> str:
    """``pp_`` + first 10 hex chars of SHA-1 of ``agent + "\\x00" + signature``."""
    raise NotImplementedError("signature.path_id")
