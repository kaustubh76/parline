"""Market price feed: what does a token of this model cost, right now, across hosts?

Source: OpenRouter's public API. ``/models`` gives every listed model with its
headline price and Hugging Face id; ``/models/{id}/endpoints`` gives the same
model's price at each host that serves it. That per-host spread is the
"market" Parline marks against.

Two modes:
* live: fetch on demand, cache in memory and on disk with a TTL;
* snapshot: a recorded JSON file (``parline/data/snapshot.json`` ships one)
  for tests, offline runs, and reproducible write-ups. Every mark records the
  snapshot time, so a number in a post can always be traced to its prices.
"""

from __future__ import annotations

import json
import os
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import httpx

API = "https://openrouter.ai/api/v1"
SNAPSHOT = os.path.join(os.path.dirname(__file__), "data", "snapshot.json")

# Price fetches run on their own thread. Threads do not inherit the caller's
# context, so Sentry sees no current span there and does not trace the fetch:
# the user's agent traces never gain stray spans to openrouter.ai, and the
# span hook is never re-entered from inside itself.
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parline-feed")


def _untraced_get(client: httpx.Client, url: str) -> httpx.Response:
    """GET with no current span, so Sentry's httpx integration records nothing.

    Sentry's threading integration copies the caller's scope (and its active
    span) into new threads, so a worker thread alone is not enough: the span
    has to be cleared explicitly in a fresh scope.
    """
    try:
        import sentry_sdk
        with sentry_sdk.new_scope() as scope:
            scope.span = None
            return client.get(url)
    except ImportError:  # pragma: no cover
        return client.get(url)


def _f(v) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x >= 0 else None  # OpenRouter uses -1 for "variable" pricing


@dataclass
class Venue:
    provider: str
    p_in: float           # USD per input token
    p_out: float          # USD per output token
    quantization: str = ""
    uptime: Optional[float] = None

    def cost(self, tin: int, tout: int) -> float:
        return tin * self.p_in + tout * self.p_out


@dataclass
class Quote:
    model_id: str
    asof: str
    venues: List[Venue] = field(default_factory=list)

    @property
    def priced(self) -> List[Venue]:
        return [v for v in self.venues if v.p_in or v.p_out]  # drop free tiers

    def best(self, tin: int, tout: int) -> Optional[Venue]:
        vs = self.priced
        return min(vs, key=lambda v: v.cost(tin, tout)) if vs else None

    def mid_cost(self, tin: int, tout: int) -> Optional[float]:
        """Median host cost for this exact token mix: the market mid."""
        vs = self.priced
        if not vs:
            return None
        return statistics.median(v.cost(tin, tout) for v in vs)

    def venue(self, provider: str) -> Optional[Venue]:
        p = (provider or "").lower().replace(" ", "").replace("-", "")
        if not p:
            return None
        for v in self.priced:
            name = v.provider.lower().replace(" ", "").replace("-", "")
            if name == p or name.startswith(p) or p.startswith(name):
                return v
        return None


class PriceFeed:
    def __init__(self, snapshot: Optional[str] = SNAPSHOT, live: bool = False,
                 ttl_s: int = 3600, cache_path: Optional[str] = None,
                 http: Optional[httpx.Client] = None) -> None:
        self.live = live
        self.ttl_s = ttl_s
        self.cache_path = cache_path
        self.http = http or (httpx.Client(timeout=20) if live else None)
        self._lock = threading.Lock()
        self.asof = ""
        self.catalog: List[Dict] = []
        self._endpoints: Dict[str, List[Dict]] = {}
        self._fetched_at: Dict[str, float] = {}
        if snapshot and os.path.exists(snapshot):
            self._load(snapshot)
        if cache_path and os.path.exists(cache_path):
            self._load(cache_path)
        if live and not self.catalog:
            self.refresh_catalog()

    # ------------------------------------------------------------ loading
    def _load(self, path: str) -> None:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        self.asof = d.get("asof", self.asof)
        self.catalog = d.get("catalog") or self.catalog
        self._endpoints.update(d.get("endpoints") or {})

    def save(self, path: str) -> None:
        with self._lock, open(path, "w", encoding="utf-8") as fh:
            json.dump({"source": API, "asof": self.asof, "catalog": self.catalog,
                       "endpoints": self._endpoints}, fh)

    def refresh_catalog(self) -> None:
        r = _POOL.submit(_untraced_get, self.http, f"{API}/models").result(timeout=30)
        r.raise_for_status()
        self.catalog = [{"id": m["id"], "hf": m.get("hugging_face_id") or "",
                         "name": m.get("name", ""), "prompt": m["pricing"].get("prompt"),
                         "completion": m["pricing"].get("completion"),
                         "open_weight": m.get("is_open_weight")} for m in r.json()["data"]]
        self.asof = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def _endpoints_for(self, model_id: str) -> List[Dict]:
        stale = time.time() - self._fetched_at.get(model_id, 0) > self.ttl_s
        if self.live and (model_id not in self._endpoints or stale):
            try:
                r = _POOL.submit(_untraced_get, self.http,
                                 f"{API}/models/{model_id}/endpoints").result(timeout=30)
                r.raise_for_status()
                eps = r.json()["data"]["endpoints"]
                with self._lock:
                    self._endpoints[model_id] = [{
                        "provider": e.get("provider_name"), "tag": e.get("tag"),
                        "prompt": e["pricing"].get("prompt"),
                        "completion": e["pricing"].get("completion"),
                        "quantization": e.get("quantization"),
                        "uptime_30m": e.get("uptime_last_30m")} for e in eps]
                    self._fetched_at[model_id] = time.time()
                    self.asof = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                if self.cache_path:
                    self.save(self.cache_path)
            except Exception:  # network, timeout, schema: fall back to what we have
                self._fetched_at[model_id] = time.time()  # do not hammer a failing API
        return self._endpoints.get(model_id, [])

    # -------------------------------------------------------------- query
    def quote(self, model_id: str) -> Optional[Quote]:
        venues = []
        for e in self._endpoints_for(model_id):
            pi, po = _f(e.get("prompt")), _f(e.get("completion"))
            if pi is None or po is None:
                continue
            venues.append(Venue(e.get("provider") or "?", pi, po,
                                e.get("quantization") or "", e.get("uptime_30m")))
        if not venues:  # no per-host data: fall back to the catalog headline price
            m = next((m for m in self.catalog if m["id"] == model_id), None)
            pi, po = (_f(m.get("prompt")), _f(m.get("completion"))) if m else (None, None)
            if pi is None or po is None:
                return None
            venues = [Venue("catalog", pi, po)]
        return Quote(model_id, self.asof, venues)
