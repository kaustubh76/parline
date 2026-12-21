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
"""

from __future__ import annotations

from collections.abc import Sequence

from ..types import Ledger, Par, Step


def waste_calls(steps: Sequence[Step]) -> list[Step]:
    """Chat steps that qualify as waste under the rule above. Steps are in time order."""
    raise NotImplementedError("ledger.waste_calls: spec 6.8")


def build(steps: Sequence[Step], par: Par | None, broken: bool,
          duration_s: float) -> Ledger:
    """Ledger for one run. Every component key in conventions.COMPONENTS is present
    (0.0 when unused) whenever par is present or the run is broken."""
    raise NotImplementedError("ledger.build: spec 6.8")


def classify_run(ledger: Ledger, broken: bool, on_par_ratio: float = 1.25) -> str:
    """Check in this order: unpriced (no priced call) · blind (broken) · no_par_yet ·
    on_par (ratio ≤ on_par_ratio) · over_par (< 2.0) · far_over_par (≥ 2.0)."""
    raise NotImplementedError("ledger.classify_run: spec 6.8")
