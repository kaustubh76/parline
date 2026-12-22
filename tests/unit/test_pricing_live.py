"""Live price feed and mark edge cases beyond the skeleton contract. No network: MockTransport."""

import json
import time

import httpx
import pytest

from parline.config import FeedConfig
from parline.pricing.feed import PriceFeed
from parline.pricing.mark import mark_call
from parline.types import Quote, Venue

pytestmark = pytest.mark.unit
MODEL = "qwen/qwen3.8-27b"


def endpoints_body(*rows):
    return {"data": {"id": MODEL, "endpoints": [
        {"provider_name": p, "pricing": {"prompt": pi, "completion": po},
         "quantization": "fp8", "uptime_last_30m": 99.0} for p, pi, po in rows]}}


class Recorder(httpx.MockTransport):
    def __init__(self, handler):
        self.calls = []

        def wrapped(request):
            self.calls.append(str(request.url))
            return handler(request)
        super().__init__(wrapped)


def test_snapshot_mode_never_touches_the_network():
    f = PriceFeed(FeedConfig(cache_path=None))
    f._transport = Recorder(lambda r: pytest.fail("network used in snapshot mode"))
    f.refresh([MODEL], wait=True)
    assert f.quote(MODEL) is not None and f._transport.calls == []


def test_live_success_replaces_snapshot_venues_and_persists_a_reusable_cache(tmp_path):
    cache = tmp_path / "prices.json"
    t = Recorder(lambda r: httpx.Response(200, json=endpoints_body(
        ("A", "0.0000001", "0.0000002"), ("B", "0.0000003", "0.0000004"))))
    f = PriceFeed(FeedConfig(live=True, cache_path=str(cache)))
    f._transport = t
    f.refresh([MODEL], wait=True)
    q = f.quote(MODEL)
    assert [v.provider for v in q.venues] == ["A", "B"]
    assert q.asof != "2026-12-20T11:06:43Z" and f.asof == q.asof
    assert t.calls == [f"https://openrouter.ai/api/v1/models/{MODEL}/endpoints"]
    # the cache uses the snapshot schema: it can be frozen and used as a snapshot
    frozen = PriceFeed(FeedConfig(snapshot_path=str(cache), cache_path=None))
    assert [v.provider for v in frozen.quote(MODEL).venues] == ["A", "B"]
    assert json.loads(cache.read_text())["fetched"][MODEL] > 0


def test_live_cache_is_used_on_restart_without_refetching(tmp_path):
    cache = str(tmp_path / "prices.json")
    f = PriceFeed(FeedConfig(live=True, cache_path=cache))
    f._transport = Recorder(lambda r: httpx.Response(200, json=endpoints_body(("A", "1e-7", "2e-7"))))
    f.refresh([MODEL], wait=True)
    g = PriceFeed(FeedConfig(live=True, cache_path=cache))
    g._transport = Recorder(lambda r: pytest.fail("fresh cache must not be refetched"))
    assert [v.provider for v in g.quote(MODEL).venues] == ["A"]


def test_failed_fetch_backs_off_instead_of_hammering():
    t = Recorder(lambda r: httpx.Response(503))
    f = PriceFeed(FeedConfig(live=True, cache_path=None))
    f._transport = t
    f.refresh([MODEL], wait=True)
    for _ in range(5):
        assert f.quote(MODEL) is not None          # snapshot fallback, no new fetch queued
    assert len(t.calls) == 1


def test_malformed_live_body_falls_back_to_snapshot():
    f = PriceFeed(FeedConfig(live=True, cache_path=None))
    f._transport = Recorder(lambda r: httpx.Response(200, content=b"<html>oops"))
    f.refresh([MODEL], wait=True)
    assert len(f.quote(MODEL).venues) == 24


def test_unsafe_model_ids_are_never_fetched():
    f = PriceFeed(FeedConfig(live=True, cache_path=None))
    f._transport = Recorder(lambda r: pytest.fail("unsafe id fetched"))
    f.refresh(["../../etc/passwd", "a b/c", "x?y=1"], wait=True)


# ----------------------------------------------------------------- marks
Q = Quote("m", "t", (Venue("PrimeIntellect", 1e-7, 1e-7, "fp8"), Venue("PrimeIntellect", 3e-7, 3e-7, "fp8"),
                     Venue("PrimeIntellect", 5e-7, 5e-7, "fp8"), Venue("Other", 9e-7, 9e-7, "bf16")))


def test_host_with_several_endpoints_is_priced_at_its_median():
    m = mark_call(Q, 1000, 0, served_by="primeintellect")
    assert m.paid == pytest.approx(1000 * 3e-7) and m.paid_basis == "host_price"
    assert m.host == "PrimeIntellect" and m.hosts == 4


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -0.01])
def test_invalid_billed_amounts_are_ignored(bad):
    m = mark_call(Q, 1000, 0, served_by="Other", billed_usd=bad)
    assert m.paid_basis == "host_price"


def test_unknown_served_by_keeps_the_name_but_no_host_price():
    m = mark_call(Q, 1000, 0, provider="openrouter", served_by="NewHost")
    assert m.paid is None and m.host == "NewHost"
    m = mark_call(Q, 1000, 0, provider="openrouter", served_by="NewHost", billed_usd=0.001)
    assert (m.paid, m.paid_basis, m.host) == (0.001, "billed", "NewHost")


def test_served_by_beats_provider():
    m = mark_call(Q, 1000, 0, provider="Other", served_by="PrimeIntellect")
    assert m.host == "PrimeIntellect"


OTHER = "openai/gpt-oss-20b"


def _cache_with(path, fetched):
    """A price cache in the file's own schema: every model gets one venue, its own fetch time,
    and the file-wide ``asof`` is the newest fetch (what ``save_cache`` writes)."""
    venue = {"provider": "A", "prompt": "1e-7", "completion": "2e-7", "quantization": "fp8",
             "uptime_30m": 99.0}
    newest = max(fetched.values())
    path.write_text(json.dumps({
        "source": "test", "asof": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(newest)),
        "catalog": [], "endpoints": {m: [venue] for m in fetched}, "fetched": fetched}))


def test_each_cached_model_keeps_its_own_fetch_time(tmp_path):
    """Review finding: on load every cached model got the file-wide newest ``asof``, so a
    month-old quote was labelled with today's date in marks and issues."""
    cache = tmp_path / "prices.json"
    _cache_with(cache, {MODEL: 1_700_000_000.0, OTHER: time.time()})
    f = PriceFeed(FeedConfig(live=True, cache_path=str(cache), ttl_s=10**10))
    f._transport = Recorder(lambda r: pytest.fail("a fresh cache must not be refetched"))
    assert f.quote(MODEL).asof == "2023-11-14T22:13:20Z"
    assert f.quote(OTHER).asof != "2023-11-14T22:13:20Z"


def test_prices_refresh_does_not_call_a_failed_fetch_live(tmp_path, monkeypatch, capsys):
    """Review finding: an old cached quote made a failed refresh print 'live' and exit 0."""
    from parline.report.cli import EXIT_OK, main

    cache = tmp_path / "prices.json"
    _cache_with(cache, {MODEL: 1_700_000_000.0})
    monkeypatch.setattr(PriceFeed, "_http_transport",
                        lambda self: httpx.MockTransport(lambda r: httpx.Response(503)))
    code = main(["prices", "--refresh", MODEL, "--cache", str(cache)])
    out = capsys.readouterr().out
    assert code != EXIT_OK
    assert "live" not in out and "2023-11-14T22:13:20Z" in out, out
