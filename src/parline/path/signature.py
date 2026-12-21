"""Canonical, low-cardinality path signature of a run (spec 6.3).

Stability matters more than detail: the same behaviour must give the same
string, so a 7-call loop and a 40-call loop group together. Cardinality is the
enemy: every distinct signature is a distinct value in Explore.

Grammar (what a reader of a Sentry attribute sees):

    signature := (part " > ")* "=>" terminal
    part      := token | token "x" bucket | "(" token "|" token ")x" bucket
    token     := tool ":" outcome | "agent[" name "]:" outcome
    bucket    := "2" | "3-5" | "6+"        (a lone token carries no count)

Names are sanitised so they can never break that grammar.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence

from ..types import Step

_GRAMMAR_CHARS = re.compile(r"[>|()\[\]\s]+")


def ordered(steps: Sequence[Step]) -> list[Step]:
    """Steps in time order. Ties broken by span id so input order never matters."""
    return sorted(steps, key=lambda s: (s.start, s.end, s.span_id))


def bucket(n: int) -> str:
    """Count bucket: 1 → "1", 2 → "2", 3–5 → "3-5", ≥6 → "6+"."""
    if n <= 1:
        return "1"
    if n == 2:
        return "2"
    if n <= 5:
        return "3-5"
    return "6+"


def _clean(name: str) -> str:
    return _GRAMMAR_CHARS.sub("_", name.strip()) or "unknown"


def step_token(step: Step) -> str:
    """``name:outcome`` for tools; ``agent[name]:outcome`` for sub-agents."""
    if step.kind == "agent":
        return f"agent[{_clean(step.name)}]:{step.outcome}"
    return f"{_clean(step.name)}:{step.outcome}"


def run_length(tokens: Sequence[str]) -> list[tuple[str, int]]:
    """Collapse consecutive equal tokens: [a,a,b] → [(a,2),(b,1)]."""
    runs: list[tuple[str, int]] = []
    for tok in tokens:
        if runs and runs[-1][0] == tok:
            runs[-1] = (tok, runs[-1][1] + 1)
        else:
            runs.append((tok, 1))
    return runs


def _render(token: str, n: int) -> str:
    return token if n == 1 else f"{token}x{bucket(n)}"


def fold_cycles(runs: Sequence[tuple[str, int]]) -> list[str]:
    """Render runs, folding A,B,A,B,… (each of length 1, ≥2 repetitions) to ``(A|B)x{bucket}``.

    Runs of length > 1 render as ``token`` (n == 1) or ``token x{bucket}`` written
    ``{token}x{bucket(n)}``. Example: [(a,1),(b,1),(a,1),(b,1),(a,1),(b,1)] → ["(a|b)x3-5"].
    Folding is greedy, left to right.
    """
    out: list[str] = []
    i, n = 0, len(runs)
    while i < n:
        if i + 1 < n and runs[i][1] == 1 and runs[i + 1][1] == 1:
            a, b = runs[i][0], runs[i + 1][0]
            reps, j = 0, i
            while j + 1 < n and runs[j] == (a, 1) and runs[j + 1] == (b, 1):
                reps += 1
                j += 2
            if reps >= 2:
                out.append(f"({a}|{b})x{bucket(reps)}")
                i = j
                continue
        out.append(_render(*runs[i]))
        i += 1
    return out


def terminal_of(steps: Sequence[Step]) -> str:
    """Terminal token from the last chat step by start time: ``toolcall`` → ``budget``;
    no chat steps → ``nomodel``."""
    chats = [s for s in ordered(steps) if s.kind == "chat"]
    if not chats:
        return "nomodel"
    outcome = chats[-1].outcome
    return "budget" if outcome == "toolcall" else outcome


def build_signature(steps: Sequence[Step]) -> str:
    """Order by (start, end); tool and agent steps become tokens; RLE; fold;
    append ``=>{terminal}``;
    join with `` > ``. Only a terminal → just ``=>answer`` etc."""
    seq = ordered(steps)
    tokens = [step_token(s) for s in seq if s.kind in ("tool", "agent")]
    parts = fold_cycles(run_length(tokens))
    parts.append(f"=>{terminal_of(seq)}")
    return " > ".join(parts)


def path_id(agent: str, signature: str) -> str:
    """``pp_`` + first 10 hex chars of SHA-1 of ``agent + "\\x00" + signature``."""
    digest = hashlib.sha1(f"{agent}\x00{signature}".encode(), usedforsecurity=False)
    return "pp_" + digest.hexdigest()[:10]
