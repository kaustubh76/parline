"""Map a raw model string to a catalog id (spec 6.5).

The raw string is whatever the app put in ``gen_ai.response.model``:
``qwen3.8:27b`` (Ollama), ``Qwen/Qwen3.8-27B-Instruct`` (Hugging Face),
``accounts/fireworks/models/qwen3p8-27b`` (Fireworks), ``qwen3.8-27b-q4_k_m.gguf``.

The cost of a wrong match is a confidently wrong price, which is worse than no
price. So: refuse when sizes disagree, refuse below threshold, prefer None.
Acceptance bar (tests/unit/test_resolve.py): 0 wrong matches on the fixture
list; ≥90% of the listed resolvable names resolved.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..config import ResolverConfig
from ..types import Match


def normalise(raw: str) -> str:
    """Lower-case; strip vendor path prefixes (``accounts/x/models/``, ``org/``); strip
    ``.gguf``; keep the last path segment; ``:`` and ``_`` → ``-``;
    a ``p`` between digits becomes a dot (``3p8`` → ``3.8``)."""
    raise NotImplementedError("resolve.normalise")


def tokens(name: str) -> set[str]:
    """Split on ``-_/.`` boundaries except inside version numbers (keep ``3.8``).
    Drop noise: instruct, chat, it, hf, latest, gguf, fp8/fp16/bf16, q4_k_m-style quant tags,
    and single letters."""
    raise NotImplementedError("resolve.tokens")


def size_tokens(toks: Iterable[str]) -> set[str]:
    """Parameter-size tokens: ``27b``, ``8b``, ``120b``, ``a3b``, ``e4b``, ``500m``."""
    raise NotImplementedError("resolve.size_tokens")


class Resolver:
    def __init__(self, model_ids: Iterable[str], hf_index: dict[str, str],
                 config: ResolverConfig) -> None:
        """Pre-tokenise every catalog id once. Cache results per raw string (bounded LRU, 4096)."""
        raise NotImplementedError

    def resolve(self, raw: str | None) -> Match | None:
        """Order: alias → exact (after normalise) → Hugging Face id → fuzzy.

        Confidence: alias 1.0 · exact 1.0 · Hugging Face 0.98 · fuzzy = the Jaccard score.
        Fuzzy: if the query has a size token, a candidate must share one; score = Jaccard
        of token sets; ties go to the shorter id; accept if score ≥ threshold (0.6).
        """
        raise NotImplementedError("Resolver.resolve: spec 6.5")
