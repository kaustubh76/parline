"""Map a raw model string to a catalog id (spec 6.5).

The raw string is whatever the app put in ``gen_ai.response.model``:
``qwen3.8:27b`` (Ollama), ``Qwen/Qwen3.8-27B-Instruct`` (Hugging Face),
``accounts/fireworks/models/qwen3p8-27b`` (Fireworks), ``qwen3.8-27b-q4_k_m.gguf``.

The cost of a wrong match is a confidently wrong price, which is worse than no
price. So: refuse when sizes disagree; when the name states no size, refuse a
catalog model that says more than the name does (a size, "plus", "coder"); refuse
below threshold; prefer None.
Acceptance bar (tests/unit/test_resolve.py): 0 wrong matches on the fixture
list; ≥90% of the listed resolvable names resolved.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from collections.abc import Iterable

from ..config import ResolverConfig
from ..types import Match

# Vendor/router prefixes that say where a model is served, not what it is.
_PREFIXES = ("accounts/fireworks/models/", "openrouter/", "ollama/", "ollama_chat/",
             "together_ai/", "groq/", "hf.co/", "huggingface/", "models/", "bedrock/",
             "vertex_ai/", "azure/", "deepinfra/", "fireworks_ai/", "lm_studio/")
_NOISE = frozenset({"instruct", "it", "chat", "latest", "gguf", "hf", "awq", "gptq", "exl2",
                    "fp4", "fp8", "fp16", "bf16", "int4", "int8", "mlx", "free", "preview",
                    "model", "xs", "xxs"})
_QUANT = re.compile(r"^(q\d(k)?|iq\d.*|\d+bit|nvfp4|mxfp4|w\d+a\d+)$")
_SIZE = re.compile(r"^([ea]?\d+(\.\d+)?[bm])$")
_ALPHA_NUM = re.compile(r"^([a-z]+)(\d.*)$")
_P_BETWEEN_DIGITS = re.compile(r"(?<=\d)p(?=\d)")
_CACHE_SIZE = 4096
_MIN_FUZZY_TOKENS = 2


def _strip_prefixes(s: str) -> str:
    changed = True
    while changed:
        changed = False
        for p in _PREFIXES:
            if s.startswith(p):
                s = s[len(p):]
                changed = True
    return s


def normalise(raw: str) -> str:
    """Lower-case; strip vendor path prefixes (``accounts/x/models/``, ``org/``); strip
    ``.gguf``; keep the last path segment; ``:`` and ``_`` → ``-``;
    a ``p`` between digits becomes a dot (``3p8`` → ``3.8``)."""
    s = _strip_prefixes(raw.strip().lower())
    s = s.rsplit("/", 1)[-1]
    s = re.sub(r"\.gguf$", "", s)
    s = s.replace(":", "-").replace("_", "-")
    return _P_BETWEEN_DIGITS.sub(".", s)


def tokens(name: str) -> set[str]:
    """Split on ``-_/.`` boundaries except inside version numbers (keep ``3.8``).
    Drop noise: instruct, chat, it, hf, latest, gguf, fp8/fp16/bf16, q4_k_m-style quant tags,
    and single letters."""
    out: set[str] = set()
    for t in re.split(r"[-/\s]+", normalise(name)):
        if not t or t in _NOISE or _QUANT.match(t) or (len(t) == 1 and t.isalpha()):
            continue
        m = _ALPHA_NUM.match(t)
        if m and not _SIZE.match(t):          # qwen3.8 → qwen, 3.8 ; llama3 → llama, 3
            head, tail = m.group(1), m.group(2)
            if len(head) > 1 and head not in _NOISE:
                out.add(head)
            out.add(tail)
        else:
            out.add(t)
    return out


def size_tokens(toks: Iterable[str]) -> set[str]:
    """Parameter-size tokens: ``27b``, ``8b``, ``120b``, ``a3b``, ``e4b``, ``500m``."""
    return {t for t in toks if _SIZE.match(t)}


class Resolver:
    def __init__(self, model_ids: Iterable[str], hf_index: dict[str, str],
                 config: ResolverConfig) -> None:
        """Pre-tokenise every catalog id once. Cache results per raw string (bounded LRU, 4096)."""
        self.config = config
        self._ids = [m for m in dict.fromkeys(model_ids) if ":" not in m]
        self._id_set = {m.lower(): m for m in self._ids}
        self._hf = {k.lower(): v for k, v in hf_index.items() if ":" not in v}
        self._aliases = {k.strip().lower(): v for k, v in config.aliases.items()}
        self._tok = [(mid, tokens(mid), size_tokens(tokens(mid))) for mid in self._ids]
        self._cache: OrderedDict[str, Match | None] = OrderedDict()
        self._lock = threading.Lock()

    def resolve(self, raw: str | None) -> Match | None:
        """Order: alias → exact (after normalise) → Hugging Face id → fuzzy.

        Confidence: alias 1.0 · exact 1.0 · Hugging Face 0.98 · fuzzy = the Jaccard score.
        Fuzzy: if the query has a size token, a candidate must share one; if it has none, a
        candidate may carry no token the query lacks ("gemma3" is not gemma-3-4b, -12b or
        -27b, "qwen3.6" is not qwen3.6-plus: refuse); score = Jaccard of token sets; ties
        go to the shorter id; accept if score ≥ threshold (0.6).
        """
        if not raw or not isinstance(raw, str) or not raw.strip():
            return None
        key = raw.strip().lower()
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        match = self._resolve(key)
        with self._lock:
            self._cache[key] = match
            while len(self._cache) > _CACHE_SIZE:
                self._cache.popitem(last=False)
        return match

    def _resolve(self, key: str) -> Match | None:
        if key in self._aliases:
            return Match(self._aliases[key], 1.0, "alias")
        stripped = _strip_prefixes(key)
        for candidate in (key, stripped):
            if candidate in self._id_set:
                return Match(self._id_set[candidate], 1.0, "exact")
        for candidate in (key, stripped):
            if candidate in self._hf:
                return Match(self._hf[candidate], 0.98, "huggingface")
        return self._fuzzy(key)

    def _fuzzy(self, key: str) -> Match | None:
        # A single informative token ("gpt", "llama") names a family, not a model, and a
        # catalog id that reduces to one token ("openai/gpt-chat-latest" → {gpt}) is a
        # moving alias. Neither is enough evidence for a price: both sides need ≥ 2.
        q = tokens(key)
        if len(q) < _MIN_FUZZY_TOKENS:
            return None
        q_size = size_tokens(q)
        best: str | None = None
        best_score = 0.0
        for mid, toks, sizes in self._tok:
            if len(toks) < _MIN_FUZZY_TOKENS:
                continue
            if q_size and not (q_size & sizes):
                continue                      # parameter counts disagree: never a match
            if not q_size and not toks <= q:
                continue                      # it says more than the name (a size, "plus"):
                                              # picking one variant would be a guess
            inter = len(q & toks)
            if not inter:
                continue
            score = inter / len(q | toks)
            if (score > best_score
                    or (score == best_score and best is not None
                        and (len(mid), mid) < (len(best), best))):
                best, best_score = mid, score
        if best is not None and best_score >= self.config.threshold:
            return Match(best, round(best_score, 3), "fuzzy")
        return None
