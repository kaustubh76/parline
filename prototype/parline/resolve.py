"""Map whatever model string a span carries to a market id.

Spans say ``qwen3.8:27b`` (Ollama), ``Qwen/Qwen3.8-27B`` (Hugging Face),
``accounts/fireworks/models/qwen3p8-27b`` (Fireworks) or
``qwen3.8-27b-instruct-q4_k_m.gguf`` (llama.cpp). Sentry's price lookup
needs an exact name, which is why every local run in the challenge shows $0.

The resolver is conservative: a wrong match is worse than no match, so the
parameter count must agree whenever the name states one (a 4B model is never
priced as a 27B model), and below a similarity threshold it gives up.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Set

_PREFIXES = ("accounts/fireworks/models/", "openrouter/", "ollama/", "ollama_chat/",
             "together_ai/", "groq/", "hf.co/", "huggingface/", "models/")
_NOISE = {"instruct", "it", "chat", "latest", "gguf", "hf", "awq", "gptq", "fp8", "fp16",
          "bf16", "int4", "int8", "mlx", "free", "preview", "v", "model"}
_QUANT = re.compile(r"^(q\d(_[a-z0-9]+)*|iq\d.*|\d+bit|nvfp4|fp4|mxfp4)$")
_SIZE = re.compile(r"^(e?\d+(\.\d+)?[bm])$")


@dataclass
class Match:
    model_id: str
    confidence: float
    method: str


def _tokens(s: str) -> List[str]:
    s = s.lower().strip()
    for p in _PREFIXES:
        if s.startswith(p):
            s = s[len(p):]
    s = s.split("/")[-1]  # "Qwen/Qwen3.8-27B" -> "qwen3.8-27b"
    s = s.replace(":", "-").replace("_", "-")
    s = re.sub(r"(?<=\d)p(?=\d)", ".", s)          # fireworks: qwen3p8 -> qwen3.8
    s = re.sub(r"\.gguf$", "", s)
    raw = re.split(r"[-/\s]+", s)
    out: List[str] = []
    for t in raw:
        if not t or t in _NOISE or _QUANT.match(t) or (len(t) == 1 and t.isalpha()):
            continue
        m = re.match(r"^([a-z]+)(\d.*)$", t)  # qwen3.8 -> qwen, 3.8 ; llama3 -> llama, 3
        if m and not _SIZE.match(t):
            out += [m.group(1), m.group(2)]
        else:
            out.append(t)
    return out


def _size(tokens: Iterable[str]) -> Set[str]:
    return {t for t in tokens if _SIZE.match(t)}


class Resolver:
    def __init__(self, catalog: List[Dict], aliases: Optional[Dict[str, str]] = None,
                 threshold: float = 0.6) -> None:
        self.ids = [m["id"] for m in catalog if ":" not in m["id"]]  # skip :free/:batch variants
        self.hf = {(m.get("hf") or "").lower(): m["id"] for m in catalog if m.get("hf")}
        self.aliases = {k.lower(): v for k, v in (aliases or {}).items()}
        self.threshold = threshold
        self._tok = {i: _tokens(i.split("/", 1)[-1]) for i in self.ids}
        self._cache: Dict[str, Optional[Match]] = {}

    def resolve(self, raw: Optional[str]) -> Optional[Match]:
        if not raw:
            return None
        key = raw.strip().lower()
        if key in self._cache:
            return self._cache[key]
        self._cache[key] = m = self._resolve(key)
        return m

    def _resolve(self, key: str) -> Optional[Match]:
        if key in self.aliases:
            return Match(self.aliases[key], 1.0, "alias")
        if key in self.ids:
            return Match(key, 1.0, "exact")
        if key in self.hf:
            return Match(self.hf[key], 0.98, "huggingface")
        q = _tokens(key)
        if not q:
            return None
        qs, qsize = set(q), _size(q)
        best, best_score = None, 0.0
        for mid, toks in self._tok.items():
            ts = set(toks)
            tsize = _size(ts)
            if qsize and tsize and not (qsize & tsize):
                continue  # parameter counts disagree: never a match
            if qsize and not tsize:
                continue
            inter = len(qs & ts)
            if not inter:
                continue
            score = inter / len(qs | ts)
            if score > best_score or (score == best_score and best and len(mid) < len(best)):
                best, best_score = mid, score
        if best and best_score >= self.threshold:
            return Match(best, round(best_score, 3), "fuzzy")
        return None
