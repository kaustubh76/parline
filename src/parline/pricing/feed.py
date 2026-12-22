"""Per-host token prices (spec 8.2 + 5.7).

Two modes:
* snapshot (default): the bundled, dated ``data/snapshot.json``. Reproducible;
  every number in the write-up comes from this mode. Snapshot mode never
  touches the network and ignores the live cache.
* live: OpenRouter ``GET /api/v1/models`` and ``/models/{id}/endpoints``, cached
  for ``ttl_s``. Falls back to the snapshot on any failure.

Hard rules (each was a real bug in the prototype):
1. Never fetch on the span-processing thread while holding the hook's lock.
   Live fetches run on a single worker thread (module-level executor).
2. A live fetch must not create Sentry spans. The httpx integration would
   create one and feed it back into ``before_send_span`` → re-entrancy. Fetch
   inside ``sentry_sdk.new_scope()`` with ``scope.span = None``.
3. Never raise to the caller. Unknown model → ``None``.

Implementation note on rule 2: fetches call the httpx *transport* directly
(``handle_request``), bypassing ``httpx.Client.send``, which is the method
Sentry's httpx integration patches. That removes spans, breadcrumbs and
trace-header propagation to OpenRouter by construction; the isolated scope
with no current span is kept as a second line of defence.

The live cache file uses the snapshot schema (plus fetch times), so a refreshed
cache can be frozen and used as a snapshot: ``FeedConfig(snapshot_path=...)``.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
import logging
import math
import re
import threading
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from importlib import resources
from typing import Any

import httpx

from .. import store
from ..config import FeedConfig
from ..types import Quote, Venue

log = logging.getLogger("parline")

API = "https://openrouter.ai/api/v1"
CATALOG_VENUE = "catalog"
_SAFE_ID = re.compile(r"^[A-Za-z0-9._~-]+(/[A-Za-z0-9._~-]+)*$")
_USER_AGENT = "parline-price-feed"

_EXECUTOR: concurrent.futures.ThreadPoolExecutor | None = None
_EXECUTOR_LOCK = threading.Lock()


def _executor() -> concurrent.futures.ThreadPoolExecutor:
    """One worker thread per process, created on first use (never at import)."""
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = concurrent.futures.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="parline-feed")
        return _EXECUTOR


@contextlib.contextmanager
def _untraced() -> Iterator[None]:
    """A fresh isolation scope with no current span: nothing done inside is traced."""
    try:
        import sentry_sdk
    except ImportError:  # pragma: no cover - sentry_sdk is a hard dependency
        yield
        return
    with sentry_sdk.isolation_scope(), sentry_sdk.new_scope() as scope:
        scope.span = None
        yield


def _utc_now() -> str:
    return _iso(time.time())


def _iso(t: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


# ------------------------------------------------------------------ parsing
def _price(value: Any) -> float | None:
    """USD per token from OpenRouter's string form. None if missing or not a number."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _venue(provider: Any, p_in: Any, p_out: Any, quantization: Any = None,
           uptime: Any = None) -> Venue | None:
    """A market venue, or None for free (0/0) and variable (−1) pricing: they are not the market."""
    pi, po = _price(p_in), _price(p_out)
    if pi is None or po is None or pi < 0 or po < 0 or (pi == 0 and po == 0):
        return None
    up = _price(uptime)
    return Venue(provider=str(provider or "unknown"), p_in=pi, p_out=po,
                 quantization=str(quantization or ""), uptime=up)


def parse_models(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """OpenRouter /models body → {id: {"p_in", "p_out", "hf_id"}}. Prices are strings per token."""
    out: dict[str, dict[str, Any]] = {}
    for m in payload.get("data") or []:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        pricing = m.get("pricing") or {}
        out[str(m["id"])] = {
            "p_in": _price(pricing.get("prompt")),
            "p_out": _price(pricing.get("completion")),
            "hf_id": m.get("hugging_face_id") or "",
            "name": m.get("name") or "",
        }
    return out


def parse_endpoints(payload: dict[str, Any]) -> list[Venue]:
    """OpenRouter /models/{id}/endpoints body → venues.
    Reads provider_name, pricing, quantization, uptime_last_30m."""
    data = payload.get("data") or {}
    venues: list[Venue] = []
    for e in (data.get("endpoints") if isinstance(data, dict) else None) or []:
        if not isinstance(e, dict):
            continue
        pricing = e.get("pricing") or {}
        v = _venue(e.get("provider_name"), pricing.get("prompt"), pricing.get("completion"),
                   e.get("quantization"), e.get("uptime_last_30m"))
        if v is not None:
            venues.append(v)
    return venues


def _venue_dict(v: Venue) -> dict[str, Any]:
    """Snapshot-schema form of a venue (prices as strings, exactly as OpenRouter sends them)."""
    return {"provider": v.provider, "prompt": repr(v.p_in), "completion": repr(v.p_out),
            "quantization": v.quantization, "uptime_30m": v.uptime}


@dataclass(frozen=True)
class _Fetched:
    at: float          # unix time of the fetch
    asof: str          # ISO-8601 UTC of the same moment
    venues: tuple[Venue, ...]


class PriceFeed:
    """Thread-safe price lookup. Construct once per process.

    Test seam: ``self._transport`` (an ``httpx.BaseTransport`` or None) is passed to
    the httpx client for live fetches, so tests can inject a MockTransport.
    """

    def __init__(self, config: FeedConfig) -> None:
        """Load the snapshot immediately (cheap: one JSON file). Do not fetch in __init__."""
        self.config = config
        self._transport: httpx.BaseTransport | None = None
        self._default_transport: httpx.HTTPTransport | None = None
        self._lock = threading.RLock()
        self._live: dict[str, _Fetched] = {}
        self._failed_at: dict[str, float] = {}
        self._inflight: set[str] = set()

        snap = self._load_snapshot()
        self._source = str(snap.get("source") or API)
        self._snapshot_asof = str(snap.get("asof") or "")
        self._catalog_rows: list[dict[str, Any]] = [
            r for r in snap.get("catalog") or [] if isinstance(r, dict) and r.get("id")]
        self._catalog = {str(r["id"]): r for r in self._catalog_rows}
        self._endpoints: dict[str, tuple[Venue, ...]] = {}
        for mid, rows in (snap.get("endpoints") or {}).items():
            venues = tuple(v for v in (self._snapshot_venue(r) for r in rows or []) if v)
            if venues:
                self._endpoints[str(mid)] = venues
        if config.live:
            self._load_cache()

    # ------------------------------------------------------------ loading
    def _load_snapshot(self) -> dict[str, Any]:
        try:
            if self.config.snapshot_path:
                data = store.load_json(self.config.snapshot_path, {})
            else:
                text = resources.files("parline").joinpath("data/snapshot.json").read_text(
                    encoding="utf-8")
                data = json.loads(text)
        except (OSError, ValueError) as exc:
            log.warning("parline: price snapshot unavailable (%s); every model is unpriced", exc)
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _snapshot_venue(row: Any) -> Venue | None:
        if not isinstance(row, dict):
            return None
        return _venue(row.get("provider"), row.get("prompt"), row.get("completion"),
                      row.get("quantization"), row.get("uptime_30m"))

    def _load_cache(self) -> None:
        data = store.load_json(self.config.cache_path, {})
        if not isinstance(data, dict):
            return
        fetched = data.get("fetched") or {}
        for mid, rows in (data.get("endpoints") or {}).items():
            at = fetched.get(mid)
            venues = tuple(v for v in (self._snapshot_venue(r) for r in rows or []) if v)
            if venues and isinstance(at, (int, float)) and math.isfinite(at):
                # each model's own fetch time: the file's "asof" is only the newest of them
                self._live[str(mid)] = _Fetched(float(at), _iso(float(at)), venues)

    # ------------------------------------------------------------- lookup
    @property
    def asof(self) -> str:
        """ISO-8601 time of the price data currently in use."""
        with self._lock:
            if self.config.live and self._live:
                return max(f.asof for f in self._live.values())
        return self._snapshot_asof

    def fetched_at(self, model_id: str) -> float | None:
        """Unix time of the live quote held for ``model_id`` (fetched or from the cache)."""
        with self._lock:
            live = self._live.get(model_id)
        return live.at if live is not None else None

    def model_ids(self) -> list[str]:
        # Skip ids containing ':' (``:free``, ``:batch`` variants), spec 6.5 rule 5.
        """All catalog ids (used by the resolver). Stable order."""
        ids = [mid for mid in self._catalog if ":" not in mid]
        ids += [mid for mid in self._endpoints if mid not in self._catalog and ":" not in mid]
        return ids

    def hf_index(self) -> dict[str, str]:
        """Lower-cased Hugging Face id → catalog id, for models that declare one."""
        index: dict[str, str] = {}
        for mid in self.model_ids():
            hf = str((self._catalog.get(mid) or {}).get("hf") or "").strip().lower()
            if hf and hf not in index:
                index[hf] = mid
        return index

    def quote(self, model_id: str) -> Quote | None:
        """All priced venues for ``model_id``.

        Snapshot mode: endpoint list if present, else a single venue from the catalog
        headline price named ``"catalog"``. Snapshot schema: spec 5.7 (prices are
        strings per token; ``uptime_30m`` is a percentage).
        Live mode: cached endpoints if fresh, else schedule
        a background refresh and return what the snapshot has (never block).
        Venues priced 0/0 (free) or −1 (variable) are dropped: they are not the market.
        """
        try:
            return self._quote(model_id)
        except Exception:
            log.debug("parline: quote failed for %r", model_id, exc_info=True)
            return None

    def _quote(self, model_id: str) -> Quote | None:
        if not model_id:
            return None
        known = model_id in self._catalog or model_id in self._endpoints
        if self.config.live and known:
            with self._lock:
                live = self._live.get(model_id)
                if live is None or time.time() - live.at > self.config.ttl_s:
                    self._schedule([model_id])
            if live is not None and live.venues:
                return Quote(model_id, live.asof, live.venues)
        venues = self._endpoints.get(model_id)
        if venues:
            return Quote(model_id, self._snapshot_asof, venues)
        row = self._catalog.get(model_id)
        if row is None:
            return None
        headline = _venue(CATALOG_VENUE, row.get("prompt"), row.get("completion"))
        return Quote(model_id, self._snapshot_asof, (headline,)) if headline else None

    # ------------------------------------------------------------ refresh
    def refresh(self, model_ids: Iterable[str], wait: bool = False) -> None:
        """Fetch endpoints for these models on the worker thread. ``wait`` is for tests and CLIs."""
        if not self.config.live:
            log.debug("parline: refresh ignored in snapshot mode")
            return
        with self._lock:
            futures = self._schedule(model_ids, force=True)
        if wait and futures:
            concurrent.futures.wait(futures, timeout=self.config.timeout_s * len(futures) + 5)

    def _schedule(self, model_ids: Iterable[str],
                  force: bool = False) -> list[concurrent.futures.Future[None]]:
        """Queue fetches (caller holds ``_lock``). Skips in-flight ids and, unless forced,
        ids that failed within the last TTL (do not hammer a failing API)."""
        now = time.time()
        futures = []
        for mid in dict.fromkeys(model_ids):
            if not _SAFE_ID.match(mid) or mid in self._inflight:
                continue
            if not force and now - self._failed_at.get(mid, -math.inf) < self.config.ttl_s:
                continue
            self._inflight.add(mid)
            futures.append(_executor().submit(self._fetch_one, mid))
        return futures

    def _fetch_one(self, model_id: str) -> None:
        try:
            with _untraced():
                venues = parse_endpoints(self._get_json(f"{API}/models/{model_id}/endpoints"))
        except Exception as exc:
            with self._lock:
                self._failed_at[model_id] = time.time()
                self._inflight.discard(model_id)
            log.info("parline: live prices for %s unavailable (%s); using the snapshot",
                     model_id, exc)
            return
        with self._lock:
            self._live[model_id] = _Fetched(time.time(), _utc_now(), tuple(venues))
            self._failed_at.pop(model_id, None)
            self._inflight.discard(model_id)
        try:
            self.save_cache()
        except Exception as exc:
            log.warning("parline: could not write price cache (%s)", exc)

    def _get_json(self, url: str) -> dict[str, Any]:
        transport = self._transport or self._http_transport()
        request = httpx.Request("GET", url, headers={"Accept": "application/json",
                                                     "User-Agent": _USER_AGENT},
                                extensions={"timeout": httpx.Timeout(self.config.timeout_s)
                                            .as_dict()})
        response = transport.handle_request(request)
        try:
            body = response.read()
        finally:
            response.close()
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code} from {url}")
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError(f"unexpected body from {url}")
        return data

    def _http_transport(self) -> httpx.HTTPTransport:
        with self._lock:
            if self._default_transport is None:
                self._default_transport = httpx.HTTPTransport(retries=1)
            return self._default_transport

    def save_cache(self) -> None:
        """Persist fetched quotes to ``config.cache_path`` (atomic, see store.py)."""
        if not self.config.cache_path:
            return
        with self._lock:
            live = dict(self._live)
        if not live:
            return
        store.save_json(self.config.cache_path, {
            "source": self._source,
            "asof": max(f.asof for f in live.values()),
            "catalog": self._catalog_rows,
            "endpoints": {mid: [_venue_dict(v) for v in f.venues] for mid, f in live.items()},
            "fetched": {mid: f.at for mid, f in live.items()},
        })
