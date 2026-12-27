"""Spec 6.5 / 6.6 against the real bundled snapshot (recorded 2026-12-20)."""

import json
import os

import httpx
import pytest

from parline.config import FeedConfig, ResolverConfig
from parline.pricing.feed import PriceFeed, parse_endpoints, parse_models
from parline.pricing.mark import mark_call, median
from parline.pricing.resolve import Resolver, normalise, size_tokens, tokens
from parline.types import Quote, Venue

pytestmark = pytest.mark.unit
FIX = os.path.join(os.path.dirname(__file__), "..", "fixtures")


@pytest.fixture(scope="module")
def feed():
    return PriceFeed(FeedConfig(cache_path=None))


@pytest.fixture(scope="module")
def resolver(feed):
    return Resolver(feed.model_ids(), feed.hf_index(), ResolverConfig())


# ---------------------------------------------------------------- feed
def test_snapshot_loads(feed):
    assert feed.asof == "2026-12-20T11:06:43Z"
    # 479 catalog entries, of which 121 are :free/:batch/:tee variants (not the market,
    # spec 6.5 rule 5): 358 market ids. The skeleton's "> 400" counted the variants.
    assert len(feed.model_ids()) == 358
    assert not any(":" in m for m in feed.model_ids())


def test_quote_has_real_spread(feed):
    q = feed.quote("qwen/qwen3.8-27b")
    assert len(q.venues) >= 10
    assert all(v.p_in > 0 or v.p_out > 0 for v in q.venues)


def test_catalog_fallback_is_one_venue(feed):
    some = next(m for m in feed.model_ids() if feed.quote(m) and len(feed.quote(m).venues) == 1)
    assert feed.quote(some).venues[0].provider == "catalog"


def test_unknown_model_is_none(feed):
    assert feed.quote("nobody/nothing-9b") is None


def test_parse_models_and_endpoints():
    m = parse_models({"data": [{"id": "a/b", "hugging_face_id": "A/B",
                                "pricing": {"prompt": "0.000001", "completion": "0.000002"}}]})
    assert m["a/b"]["p_in"] == pytest.approx(1e-6) and m["a/b"]["hf_id"] == "A/B"
    v = parse_endpoints({"data": {"endpoints": [
        {"provider_name": "X", "pricing": {"prompt": "0.0000001", "completion": "0.0000002"},
         "quantization": "fp8", "uptime_last_30m": 99.5},
        {"provider_name": "Free", "pricing": {"prompt": "0", "completion": "0"}},
        {"provider_name": "Var", "pricing": {"prompt": "-1", "completion": "-1"}}]}})
    assert [x.provider for x in v] == ["X"] and v[0].quantization == "fp8"


def test_live_failure_falls_back_to_snapshot():
    def boom(req):
        return httpx.Response(503)
    f = PriceFeed(FeedConfig(live=True, cache_path=None))
    f._transport = httpx.MockTransport(boom)          # documented test seam
    f.refresh(["qwen/qwen3.8-27b"], wait=True)
    assert f.quote("qwen/qwen3.8-27b") is not None


# ------------------------------------------------------------ resolver
def test_normalise():
    assert normalise("accounts/fireworks/models/qwen3p8-27b") == "qwen3.8-27b"
    assert normalise("qwen3.8:27b") == "qwen3.8-27b"
    assert normalise("Qwen3.8-27B-Q4_K_M.gguf") == "qwen3.8-27b-q4-k-m"


def test_tokens_and_sizes():
    t = tokens("qwen3.8-27b-instruct-fp8")
    assert {"qwen", "3.8", "27b"} <= t and "instruct" not in t and "fp8" not in t
    assert size_tokens({"qwen", "27b", "e4b", "500m", "3.8"}) == {"27b", "e4b", "500m"}


def test_resolver_fixture_list(resolver):
    """0 wrong is a hard requirement. Missing is tolerated up to 10%."""
    cases = json.load(open(os.path.join(FIX, "resolver_names.json")))
    wrong, missed = [], []
    for raw, expected in cases["resolve"].items():
        got = resolver.resolve(raw)
        if got is None:
            missed.append(raw)
        elif got.model_id != expected:
            wrong.append((raw, got.model_id, expected))
    assert not wrong, wrong
    assert len(missed) <= 0.1 * len(cases["resolve"]), missed


@pytest.mark.parametrize("raw", ["qwen3:4b", "qwen3.8:4b", "my-finetune", "", None, "gpt", "llama",
                                 # no size in the name, several sizes in the catalog (review)
                                 "gpt-oss", "llama3.1", "gemma3", "qwen3.6", "qwen3-instruct",
                                 "meta-llama/Llama-3.3-Instruct", "deepseek-r1"])
def test_resolver_refuses(resolver, raw):
    assert resolver.resolve(raw) is None


@pytest.mark.parametrize("raw,expected", [("mistral-nemo", "mistralai/mistral-nemo"),
                                          ("claude-sonnet-4.5", "anthropic/claude-sonnet-4.5"),
                                          ("gpt-4o-mini", "openai/gpt-4o-mini")])
def test_size_less_names_still_match_size_less_models(resolver, raw, expected):
    got = resolver.resolve(raw)
    assert got is not None and got.model_id == expected


def test_alias_and_confidence(feed):
    r = Resolver(feed.model_ids(), feed.hf_index(),
                 ResolverConfig(aliases={"house": "openai/gpt-oss-20b"}))
    m = r.resolve("house")
    assert (m.model_id, m.method, m.confidence) == ("openai/gpt-oss-20b", "alias", 1.0)
    assert r.resolve("Qwen/Qwen3.8-27B").method in {"huggingface", "exact"}


# ---------------------------------------------------------------- marks
Q = Quote("m", "t", (Venue("A", 1e-7, 4e-7, "fp8"), Venue("B", 2e-7, 2e-7, "bf16"),
                     Venue("Deep Infra", 3e-7, 9e-7, "fp8")))


def test_median():
    assert median([3, 1, 2]) == 2 and median([1, 2, 3, 4]) == 2.5


def test_mid_is_median_of_costs_for_the_mix_and_best_depends_on_mix():
    # Input-heavy mix: A is cheapest. Output-heavy mix: B is. "Best host" depends on the mix.
    m = mark_call(Q, 10_000, 100)
    costs = sorted([10_000 * 1e-7 + 100 * 4e-7, 10_000 * 2e-7 + 100 * 2e-7, 10_000 * 3e-7 + 100 * 9e-7])
    assert m.mid == pytest.approx(costs[1]) and m.best == pytest.approx(costs[0])
    assert m.best_host == "A" and m.hosts == 3
    m2 = mark_call(Q, 100, 10_000)
    assert m2.best_host == "B"


def test_paid_basis_order():
    assert mark_call(Q, 1000, 100, provider="openrouter", billed_usd=0.0005).paid_basis == "billed"
    hp = mark_call(Q, 1000, 100, served_by="deepinfra")
    assert hp.paid_basis == "host_price" and hp.host == "Deep Infra"
    assert hp.provider_gap == pytest.approx(hp.paid - hp.mid)
    assert mark_call(Q, 1000, 100, provider="ollama").paid is None
    assert mark_call(Q, 1000, 100, provider="ollama", billed_usd=0.1).paid is None


def test_a_call_billed_zero_is_judged_at_market():
    """A free endpoint bills $0. That is a promotion, not a market price: counted as paid it
    would make every free run cost $0 and no release could be over par. The host that served
    it is still named."""
    m = mark_call(Q, 1000, 100, provider="openrouter", served_by="deepinfra", billed_usd=0.0)
    assert m.paid is None and m.paid_basis is None and m.provider_gap is None
    assert m.host == "Deep Infra" and m.mid > 0
    assert mark_call(Q, 1000, 100, provider="openrouter", billed_usd=1e-9).paid == 1e-9
