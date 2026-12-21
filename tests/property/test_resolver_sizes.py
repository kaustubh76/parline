"""Spec 12 (property layer): the resolver never maps a model across parameter sizes.

For every catalog id that states a size, ask for the same name at a different size
(Ollama style, GGUF style, Hugging Face style). The answer must be None or a model of
the requested size, never a model of another size. A 4B model priced as a 27B model is
the failure this guards against.
"""

import re

import pytest

from parline.config import FeedConfig, ResolverConfig
from parline.pricing.feed import PriceFeed
from parline.pricing.resolve import Resolver, size_tokens, tokens

pytestmark = pytest.mark.property
OTHER_SIZES = ("1b", "4b", "13b", "70b", "405b")
_SIZE_IN_SLUG = re.compile(r"-(\d+(?:\.\d+)?b)(?=-|$)")


def _sized_ids():
    feed = PriceFeed(FeedConfig(cache_path=None))
    resolver = Resolver(feed.model_ids(), feed.hf_index(), ResolverConfig())
    cases = []
    for mid in feed.model_ids():
        slug = mid.split("/", 1)[-1]
        m = _SIZE_IN_SLUG.search(slug)
        if m:
            cases.append((mid, slug[:m.start()], m.group(1)))
    return resolver, cases


RESOLVER, CASES = _sized_ids()


def test_there_are_enough_sized_ids_to_mean_something():
    assert len(CASES) >= 50


@pytest.mark.parametrize("mid,base,size", CASES, ids=[c[0] for c in CASES])
def test_never_maps_across_sizes(mid, base, size):
    for other in OTHER_SIZES:
        if other == size:
            continue
        for raw in (f"{base}:{other}", f"{base}-{other}-instruct-q4_k_m.gguf",
                    f"Org/{base.upper()}-{other.upper()}"):
            got = RESOLVER.resolve(raw)
            if got is not None:
                assert other in size_tokens(tokens(got.model_id)), (raw, got.model_id)


@pytest.mark.parametrize("mid,base,size", CASES, ids=[c[0] for c in CASES])
def test_own_size_resolves_to_same_family_and_size(mid, base, size):
    got = RESOLVER.resolve(f"{base}:{size}")
    assert got is not None, f"{base}:{size} should resolve (to {mid} or a sibling)"
    assert size in size_tokens(tokens(got.model_id)), (base, size, got.model_id)
