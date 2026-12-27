"""Mark one model call to market (spec 6.6).

mid  = median over venues of (tokens_in·p_in + tokens_out·p_out). Median, not
       mean: one premium host must not move it.
best = the cheapest venue for this exact token mix (not the cheapest input price).
paid = billed cost if the app supplied one, else the serving host's price if
       the host is known and in the venue list, else None. Local providers never
       have a paid price. Neither does a call billed exactly $0 (a free endpoint,
       e.g. OpenRouter's ``:free`` models): $0 is a promotion, not a market price,
       just as free venues are left out of the market. Counted as paid, it would
       make every free run cost $0 and put no release over par. So the call is
       judged at market, like a local one, and the app's $0 stays on the span
       as the bill it reported.
If the quote holds only the catalog headline price, it is one venue named
``catalog`` and mid == best == that price (``hosts`` = 1: say so in the UI).

A host that serves the model on several endpoints (``flex``, ``fast``, regions)
appears once per endpoint. When the app names that host, which endpoint served
the call is unknown, so its price is the median of that host's endpoints for
this token mix. Use the billed amount when the provider returns one.
"""

from __future__ import annotations

import math
import re

from .. import conventions as C
from ..types import Mark, Quote, Venue

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def venue_cost(p_in: float, p_out: float, tokens_in: int, tokens_out: int) -> float:
    return tokens_in * p_in + tokens_out * p_out


def median(values: list[float]) -> float:
    """Median; even length → mean of the two middle values. Raises on empty."""
    if not values:
        raise ValueError("median of an empty list")
    s = sorted(values)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else (s[mid - 1] + s[mid]) / 2


def host_key(name: str | None) -> str:
    """Comparable host name: ``Deep Infra`` == ``deepinfra`` == ``deep-infra``."""
    return _NON_ALNUM.sub("", (name or "").lower())


def is_local(provider: str | None) -> bool:
    return (provider or "").strip().lower() in C.LOCAL_PROVIDERS


def mark_call(quote: Quote, tokens_in: int, tokens_out: int, provider: str | None = None,
              served_by: str | None = None, billed_usd: float | None = None) -> Mark:
    """Build the Mark. Host matching is case-insensitive and ignores spaces/hyphens
    (``Deep Infra`` == ``deepinfra``). ``served_by`` wins over ``provider``."""
    if not quote.venues:
        raise ValueError(f"quote for {quote.model_id} has no venues")
    tin, tout = max(0, int(tokens_in)), max(0, int(tokens_out))
    priced = [(venue_cost(v.p_in, v.p_out, tin, tout), v) for v in quote.venues]
    mid = median([c for c, _ in priced])
    best_cost, best = min(priced, key=lambda cv: cv[0])

    paid: float | None = None
    basis: str | None = None
    host: str | None = None
    if not is_local(provider):
        named = served_by or provider            # served_by is the truth when present
        same_host = _venues_of(quote.venues, named)
        if same_host:
            host = same_host[0].provider
        elif served_by:
            host = served_by
        if billed_usd is not None and math.isfinite(billed_usd) and billed_usd > 0:
            paid, basis = float(billed_usd), "billed"
        elif billed_usd == 0:
            pass                                 # a free call: judged at market (docstring)
        elif same_host:
            paid = median([venue_cost(v.p_in, v.p_out, tin, tout) for v in same_host])
            basis = "host_price"

    return Mark(
        model_id=quote.model_id, asof=quote.asof, hosts=len(quote.venues),
        mid=mid, best=best_cost, best_host=best.provider,
        best_quantization=best.quantization or "unknown",
        paid=paid,
        paid_basis="billed" if basis == "billed" else "host_price" if basis else None,
        host=host,
    )


def _venues_of(venues: tuple[Venue, ...], name: str | None) -> list[Venue]:
    key = host_key(name)
    if not key:
        return []
    return [v for v in venues if host_key(v.provider) == key]
