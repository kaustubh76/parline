"""The shortfall ledger (spec 6.8). The core of the product.

Notation for one run with priced model calls c_1..c_k:
    A = Σ mid_j                      market cost of the run
    V = Σ (paid_j − mid_j)           over calls that have a paid price (may be negative)
    actual = A + V

Broken run (path verdict broken):
    failure = actual; waste = detour = bloat = provider = 0
    over_par = actual; dominant = "failure"; top_span = most expensive call
    (a failed run bought nothing, so all of it is the shortfall, par or not)

No par yet: marks only. Ledger has cost_mid / cost_actual / provider, no components.

Otherwise, with par P, par calls n_P, per-call par p = P / n_P:
    waste calls  = model calls that start after a failed tool call and end before
                   the next tool call, when that next call is to the SAME tool
                   (the turn only decided to retry).  W = Σ mid of waste calls
    detour  D = (k − |waste| − n_P) × p        (negative when fewer turns than par)
    bloat   B = (A − W) − P − D                (cost per productive turn above par's)
    provider  = V
    Identity (property-tested, |error| ≤ 1e-9):
        W + D + B + V == actual − P == over_par
    dominant = largest POSITIVE component (tie order = conventions.COMPONENTS),
               only when over_par > 0, else "none"
    top_span = most expensive waste call if dominant is "waste",
               else the most expensive productive call
    ratio = actual / P;  efficiency = P / actual

Unpriced calls are excluded from A and counted in ``unpriced_calls``; coverage
below 1 makes the run ineligible for par (see par.py) but it is still judged.

Numerics: components are rounded to 1e-12 USD (a millionth of a cent) before the
dominant cause is chosen, so floating-point dust can never decide which cause a
Sentry issue is grouped under. The identity still holds to well within 1e-9.
"""

from __future__ import annotations

from collections.abc import Sequence

from .. import conventions as C
from ..path.signature import ordered
from ..types import Ledger, Par, Step

FAR_OVER_PAR_RATIO = 2.0
_PICO = 12            # decimal places kept on components (1e-12 USD)


def call_cost(step: Step) -> float:
    """What one priced call actually cost: paid when known, else the market mid."""
    if step.mark is None:
        return 0.0
    return step.mark.paid if step.mark.paid is not None else step.mark.mid


def waste_calls(steps: Sequence[Step]) -> list[Step]:
    """Chat steps that qualify as waste under the rule above. Steps are in time order."""
    seq = ordered(steps)
    waste: list[Step] = []
    for i, step in enumerate(seq):
        if step.kind != "chat":
            continue
        prev = next((s for s in reversed(seq[:i]) if s.kind != "chat"), None)
        nxt = next((s for s in seq[i + 1:] if s.kind != "chat"), None)
        if (prev is not None and nxt is not None
                and prev.kind == "tool" and nxt.kind == "tool"
                and prev.outcome in C.FAILED_OUTCOMES and nxt.name == prev.name):
            waste.append(step)
    return waste


def _costliest(steps: Sequence[Step]) -> str:
    """Span id of the most expensive call; ties go to the earliest."""
    best: Step | None = None
    for s in steps:
        if best is None or call_cost(s) > call_cost(best):
            best = s
    return best.span_id if best is not None else ""


def _dominant(components: dict[str, float], over_par: float) -> str:
    if over_par <= 0:
        return "none"
    # max by value; on a tie the earlier component in conventions.COMPONENTS wins
    return max(C.COMPONENTS, key=lambda c: (components[c], -C.COMPONENTS.index(c)))


def build(steps: Sequence[Step], par: Par | None, broken: bool,
          duration_s: float) -> Ledger:
    """Ledger for one run. Every component key in conventions.COMPONENTS is present
    (0.0 when unused) whenever par is present or the run is broken."""
    chats = [s for s in ordered(steps) if s.kind == "chat"]
    priced = [s for s in chats if s.mark is not None]
    ledger = Ledger(priced_calls=len(priced), unpriced_calls=len(chats) - len(priced))
    if not priced:
        return ledger                   # nothing is known about cost: no numbers at all

    market = sum(s.mark.mid for s in priced if s.mark is not None)
    gap = sum(s.mark.paid - s.mark.mid for s in priced
              if s.mark is not None and s.mark.paid is not None)
    actual = market + gap
    ledger.cost_mid = market
    ledger.cost_actual = actual
    ledger.provider = gap
    if par is not None:
        ledger.par = par.cost
        ledger.ratio = actual / par.cost if par.cost > 0 else None
        if par.duration_s > 0:
            ledger.duration_over_s = duration_s - par.duration_s

    if broken:
        components = {c: 0.0 for c in C.COMPONENTS}
        components["failure"] = actual   # sole non-zero part: no tie to protect, keep it exact
        ledger.components = components
        ledger.over_par = actual
        ledger.dominant = _dominant(components, actual)
        ledger.top_span = _costliest(priced)
        return ledger

    if par is None:
        return ledger                   # no par yet: marks only

    waste_ids = {s.span_id for s in waste_calls(steps)}
    waste = [s for s in priced if s.span_id in waste_ids]
    productive = [s for s in priced if s.span_id not in waste_ids]
    w = sum(s.mark.mid for s in waste if s.mark is not None)
    detour = (len(productive) - par.calls) * par.per_call
    bloat = (market - w) - par.cost - detour
    components = {
        "failure": 0.0,
        "waste": round(w, _PICO),
        "detour": round(detour, _PICO),
        "bloat": round(bloat, _PICO),
        "provider": round(gap, _PICO),
    }
    over = actual - par.cost
    ledger.components = components
    ledger.over_par = over
    ledger.waste_calls = len(waste)
    ledger.dominant = _dominant(components, over)
    ledger.top_span = _costliest(waste) if ledger.dominant == "waste" else _costliest(productive)
    return ledger


def classify_run(ledger: Ledger, broken: bool, on_par_ratio: float = 1.25) -> str:
    """Check in this order: unpriced (no priced call) · blind (broken) · no_par_yet ·
    on_par (ratio ≤ on_par_ratio) · over_par (< 2.0) · far_over_par (≥ 2.0)."""
    if ledger.priced_calls == 0:
        return "unpriced"
    if broken:
        return "blind"
    if ledger.par is None or ledger.ratio is None:
        return "no_par_yet"
    if ledger.ratio <= on_par_ratio:
        return "on_par"
    if ledger.ratio < FAR_OVER_PAR_RATIO:
        return "over_par"
    return "far_over_par"
