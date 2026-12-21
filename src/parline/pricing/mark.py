"""Mark one model call to market (spec 6.6).

mid  = median over venues of (tokens_in·p_in + tokens_out·p_out). Median, not
       mean: one premium host must not move it.
best = the cheapest venue for this exact token mix (not the cheapest input price).
paid = billed cost if the app supplied one, else the serving host's price if
       the host is known and in the venue list, else None. Local providers never
       have a paid price.
If the quote holds only the catalog headline price, it is one venue named
``catalog`` and mid == best == that price (``hosts`` = 1: say so in the UI).
"""

from __future__ import annotations

from ..types import Mark, Quote


def venue_cost(p_in: float, p_out: float, tokens_in: int, tokens_out: int) -> float:
    raise NotImplementedError


def median(values: list[float]) -> float:
    """Median; even length → mean of the two middle values. Raises on empty."""
    raise NotImplementedError


def mark_call(quote: Quote, tokens_in: int, tokens_out: int, provider: str | None = None,
              served_by: str | None = None, billed_usd: float | None = None) -> Mark:
    """Build the Mark. Host matching is case-insensitive and ignores spaces/hyphens
    (``Deep Infra`` == ``deepinfra``). ``served_by`` wins over ``provider``."""
    raise NotImplementedError("mark.mark_call: spec 6.6")
