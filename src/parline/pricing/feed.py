"""Per-host token prices (spec 8.2 + 5.7).

Two modes:
* snapshot (default): the bundled, dated ``data/snapshot.json``. Reproducible;
  every number in the write-up comes from this mode.
* live: OpenRouter ``GET /api/v1/models`` and ``/models/{id}/endpoints``, cached
  for ``ttl_s``. Falls back to the snapshot on any failure.

Hard rules (each was a real bug in the prototype):
1. Never fetch on the span-processing thread while holding the hook's lock.
   Live fetches run on a single worker thread (module-level executor).
2. A live fetch must not create Sentry spans. The httpx integration would
   create one and feed it back into ``before_send_span`` → re-entrancy. Fetch
   inside ``sentry_sdk.new_scope()`` with ``scope.span = None``.
3. Never raise to the caller. Unknown model → ``None``.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..config import FeedConfig
from ..types import Quote, Venue


class PriceFeed:
    """Thread-safe price lookup. Construct once per process.

    Test seam: ``self._transport`` (an ``httpx.BaseTransport`` or None) is passed to
    the httpx client for live fetches, so tests can inject a MockTransport.
    """

    def __init__(self, config: FeedConfig) -> None:
        """Load the snapshot immediately (cheap: one JSON file). Do not fetch in __init__."""
        raise NotImplementedError("PriceFeed.__init__: spec 8.2 + 5.7")

    @property
    def asof(self) -> str:
        """ISO-8601 time of the price data currently in use."""
        raise NotImplementedError

    def model_ids(self) -> list[str]:
        # Skip ids containing ':' (``:free``, ``:batch`` variants), spec 6.5 rule 5.
        """All catalog ids (used by the resolver). Stable order."""
        raise NotImplementedError

    def hf_index(self) -> dict[str, str]:
        """Lower-cased Hugging Face id → catalog id, for models that declare one."""
        raise NotImplementedError

    def quote(self, model_id: str) -> Quote | None:
        """All priced venues for ``model_id``.

        Snapshot mode: endpoint list if present, else a single venue from the catalog
        headline price named ``"catalog"``. Snapshot schema: spec 5.7 (prices are
        strings per token; ``uptime_30m`` is a percentage).
        Live mode: cached endpoints if fresh, else schedule
        a background refresh and return what the snapshot has (never block).
        Venues priced 0/0 (free) or −1 (variable) are dropped: they are not the market.
        """
        raise NotImplementedError("PriceFeed.quote: spec 8.2 + 5.7")

    def refresh(self, model_ids: Iterable[str], wait: bool = False) -> None:
        """Fetch endpoints for these models on the worker thread. ``wait`` is for tests and CLIs."""
        raise NotImplementedError

    def save_cache(self) -> None:
        """Persist fetched quotes to ``config.cache_path`` (atomic, see store.py)."""
        raise NotImplementedError


def parse_models(payload: dict) -> dict[str, dict]:
    """OpenRouter /models body → {id: {"p_in", "p_out", "hf_id"}}. Prices are strings per token."""
    raise NotImplementedError("feed.parse_models")


def parse_endpoints(payload: dict) -> list[Venue]:
    """OpenRouter /models/{id}/endpoints body → venues.
    Reads provider_name, pricing, quantization, uptime_last_30m."""
    raise NotImplementedError("feed.parse_endpoints")
