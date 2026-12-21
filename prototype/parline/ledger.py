"""The shortfall ledger: where did the money above par go?

Borrowed from transaction cost analysis (implementation shortfall: what you
paid minus what the clean "paper" execution would have cost, split into
causes). For an agent run:

    over_par = actual_cost - par            (successful run)
             = waste + detour + bloat + provider

    waste    model turns that only decided to retry a failed tool call
    detour   extra productive model turns beyond par's turn count
    bloat    productive turns that cost more each than par's average turn
             (re-sent history, oversized tool output, long answers)
    provider paid price above the market mid for the same tokens
             (hosted calls only; can be negative = you bought well)

A failed run delivered nothing, so its whole spend is **failure** cost:
blind spend in the plainest sense.

The identity holds exactly: components always sum to over_par, so a
dashboard can stack them without an "other" bucket.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from pathprint.classify import FAILED
from pathprint.signature import Step

from .par import Par

COMPONENTS = ("failure", "waste", "detour", "bloat", "provider")


@dataclass
class Ledger:
    cost_mid: float = 0.0          # all model calls marked at market mid
    cost_paid: Optional[float] = None   # if every hosted call's venue was known
    provider: float = 0.0          # paid - mid over calls with a known venue
    par: Optional[float] = None
    over_par: Optional[float] = None
    ratio: Optional[float] = None  # actual / par
    components: Dict[str, float] = field(default_factory=lambda: {c: 0.0 for c in COMPONENTS})
    dominant: str = ""
    top_span: str = ""             # span that carries the largest share of the excess
    priced_calls: int = 0
    unpriced_calls: int = 0
    waste_calls: int = 0
    duration_over_s: Optional[float] = None

    @property
    def coverage(self) -> float:
        n = self.priced_calls + self.unpriced_calls
        return self.priced_calls / n if n else 0.0


def _waste_chats(steps: List[Step]) -> List[Step]:
    """Model turns sitting between a failed tool call and a retry of that tool."""
    ordered = sorted(steps, key=lambda s: (s.start, s.end))
    tools = [s for s in ordered if s.kind in ("tool", "agent")]
    chats = [s for s in ordered if s.kind == "chat"]
    out: List[Step] = []
    for i, t in enumerate(tools[:-1]):
        nxt = tools[i + 1]
        if t.outcome in FAILED and nxt.name == t.name:
            out += [c for c in chats if t.end <= c.start and c.end <= nxt.start + 1e-6]
    return out


def build(steps: List[Step], par: Optional[Par], failed: bool,
          duration_s: float = 0.0) -> Ledger:
    chats = [s for s in steps if s.kind == "chat"]
    L = Ledger()
    for c in chats:
        mid = c.attrs.get("mid")
        if mid is None:
            L.unpriced_calls += 1
            continue
        L.priced_calls += 1
        L.cost_mid += mid
        paid = c.attrs.get("paid")
        if paid is not None:
            L.provider += paid - mid
    if L.priced_calls == 0:
        return L
    total = L.cost_mid + L.provider
    L.cost_paid = total

    if failed:
        L.components["failure"] = total
        L.over_par = total
        L.par = par.cost if par else None
        L.ratio = (total / par.cost) if par and par.cost else None
        L.dominant = "failure"
        biggest = max((c for c in chats if c.attrs.get("mid") is not None),
                      key=lambda c: c.attrs["mid"])
        L.top_span = biggest.span_id
        return L

    if par is None:
        return L  # priced, but nothing to compare with yet

    waste = [c for c in _waste_chats(steps) if c.attrs.get("mid") is not None]
    W = sum(c.attrs["mid"] for c in waste)
    L.waste_calls = len(waste)
    productive = L.cost_mid - W
    n_prod = L.priced_calls - len(waste)
    D = (n_prod - par.calls) * par.per_call
    B = productive - par.cost - D
    L.components.update(waste=W, detour=D, bloat=B, provider=L.provider)
    L.par = par.cost
    L.over_par = W + D + B + L.provider
    L.ratio = total / par.cost if par.cost else None
    if duration_s and par.duration_s:
        L.duration_over_s = duration_s - par.duration_s

    pos = {k: v for k, v in L.components.items() if v > 0}
    L.dominant = max(pos, key=pos.get) if (pos and L.over_par > 0) else ""
    if L.dominant == "waste" and waste:
        L.top_span = max(waste, key=lambda c: c.attrs["mid"]).span_id
    else:
        prod = [c for c in chats if c.attrs.get("mid") is not None and c not in waste]
        if prod:
            L.top_span = max(prod, key=lambda c: c.attrs["mid"]).span_id
    return L
