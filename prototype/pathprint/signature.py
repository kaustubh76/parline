"""Turn an ordered list of agent steps into a stable path fingerprint.

The signature has to be *stable* (same behaviour -> same string, so Sentry can
group it) and *low-cardinality* (so a 40-step run and a 41-step run of the same
loop do not become two issues). Three normalisations do that:

1. Model calls are not tokens of their own. They are the glue between tool
   steps; only the final model call (did the agent answer?) is kept.
2. Consecutive repeats of the same step collapse with a bucketed count:
   ``x1``, ``x2``, ``x3-5``, ``x6+``.
3. A repeating two-step cycle (A, B, A, B, ...) collapses to ``(A|B)x<bucket>``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Step:
    kind: str                 # "tool" | "chat" | "agent"
    name: str                 # tool name, model, or sub-agent name
    outcome: str              # classify.* value, or final_outcome for chat
    start: float
    end: float
    span_id: str = ""
    status: str = "ok"        # the span status Sentry itself sees
    args_key: str = ""        # canonical args, for same-args retry detection
    tokens_in: int = 0
    tokens_out: int = 0
    attrs: Dict[str, Any] = field(default_factory=dict)

    @property
    def token(self) -> str:
        if self.kind == "agent":
            return f"agent[{self.name}]:{self.outcome}"
        return f"{self.name}:{self.outcome}"

    @property
    def tokens(self) -> int:
        return int(self.tokens_in or 0) + int(self.tokens_out or 0)


def bucket(n: int) -> str:
    if n <= 2:
        return str(n)
    if n <= 5:
        return "3-5"
    return "6+"


def _rle(tokens: List[str]) -> List[List[Any]]:
    out: List[List[Any]] = []
    for t in tokens:
        if out and out[-1][0] == t:
            out[-1][1] += 1
        else:
            out.append([t, 1])
    return out


def _fold_cycles(runs: List[List[Any]]) -> List[str]:
    """Collapse A,B,A,B,... (each run of length 1) into (A|B)xN."""
    res: List[str] = []
    i = 0
    while i < len(runs):
        if (i + 3 < len(runs) and runs[i][1] == runs[i + 1][1] == 1
                and runs[i][0] != runs[i + 1][0]):
            a, b = runs[i][0], runs[i + 1][0]
            j = i
            reps = 0
            while (j + 1 < len(runs) and runs[j][0] == a and runs[j + 1][0] == b
                   and runs[j][1] == 1 and runs[j + 1][1] == 1):
                reps += 1
                j += 2
            if reps >= 2:
                res.append(f"({a}|{b})x{bucket(reps)}")
                i = j
                continue
        t, n = runs[i]
        res.append(t if n == 1 else f"{t}x{bucket(n)}")
        i += 1
    return res


def path_tokens(steps: List[Step]) -> List[str]:
    """Tool and sub-agent steps in order, plus the terminal model outcome."""
    ordered = sorted(steps, key=lambda s: (s.start, s.end))
    body = [s.token for s in ordered if s.kind in ("tool", "agent")]
    chats = [s for s in ordered if s.kind == "chat"]
    terminal = chats[-1].outcome if chats else "nomodel"
    if terminal == "toolcall":
        # last model call asked for a tool that never ran: step budget hit
        terminal = "budget"
    return body + [f"=>{terminal}"]


def build_signature(steps: List[Step], extra_terminal: Optional[str] = None) -> str:
    toks = path_tokens(steps)
    if extra_terminal:
        toks[-1] = f"{toks[-1]}[{extra_terminal}]"
    body, term = toks[:-1], toks[-1]
    folded = _fold_cycles(_rle(body))
    return " > ".join(folded + [term]) if folded else term


def path_id(agent_name: str, signature: str) -> str:
    h = hashlib.sha1(f"{agent_name}\x00{signature}".encode()).hexdigest()
    return f"pp_{h[:10]}"
