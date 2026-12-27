"""Model client: one OpenAI-compatible chat call = one ``gen_ai.chat`` span.

Span contract per call:
    op gen_ai.chat · gen_ai.request.model · gen_ai.response.model
    gen_ai.provider.name (openrouter) · gen_ai.usage.input_tokens / output_tokens
    gen_ai.output.messages (Sentry parts format) · gen_ai.response.finish_reasons
    parline.billed_usd (from OpenRouter usage accounting, when returned)
    parline.served_by (the host OpenRouter routed to, when returned)

Do not use an auto-instrumented OpenAI client: it creates its own chat spans
and you get two per call. Hand-write the span.

``Scripted`` is a deterministic fake for offline mode and tests: it plays back a
list of responses (tool calls or text) and reports token counts from a fixed
table. It must never be used for numbers in the write-up.

The span itself is written by ``agent.py``; this module only talks to the model
and normalises the response into a ``ChatResult``.

OpenRouter's free models (``…:free`` and the ``openrouter/free`` router) bill nothing and
are limited instead: 20 requests a minute and, for an account that has bought under $10 of
credit, 50 a day. Three rules keep those limits out of the measurements (spec 14.6):

* calls to a free model are spaced at least ``FREE_INTERVAL_S`` apart;
* an HTTP 429 is waited out and the call repeated (``REFUSAL_WAITS_S``, or the provider's
  ``Retry-After``). A 429 is a refusal to serve: the call never reached a model, so it was
  never billed and repeating it changes nothing the agent did. The waits are counted on the
  span (``repo_scout.refusals_waited``). The daily cap is not waited out: it lasts until
  00:00 UTC;
* ``free_calls_left()`` reads the day's remaining free calls, so the runner can stop before a
  run that could not finish (``run.py``).
Every other error status is still the provider's behaviour and stays the run's error.
"""

from __future__ import annotations

import json
import math
import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from . import net

TEMPERATURE = 0.2
MAX_TOKENS = 700
FREE_ROUTER = "openrouter/free"
FREE_INTERVAL_S = 3.1                # 20 requests a minute on free models, with a margin
REFUSAL_WAITS_S = (5.0, 10.0, 20.0, 40.0, 60.0)     # 429s waited out: 2¼ minutes in all
MAX_RETRY_AFTER_S = 120.0


def is_free(model: str) -> bool:
    """An OpenRouter free model: a ``:free`` variant or the free router."""
    m = model.strip().lower()
    return m.endswith(":free") or m == FREE_ROUTER


def refusal_wait(r: httpx.Response, default_s: float) -> float:
    """Seconds to wait after a 429: the provider's ``Retry-After`` (capped), else the default."""
    after = (r.headers.get("retry-after") or "").strip()
    if after.isdigit():
        return min(float(after), MAX_RETRY_AFTER_S)
    return default_s


def daily_cap(r: httpx.Response) -> bool:
    """The 429 says the day's free-model requests are used up (OpenRouter's
    ``free-models-per-day``): waiting minutes would not help."""
    return r.status_code == 429 and "per-day" in r.text.lower()


class LLMError(RuntimeError):
    """The provider failed (HTTP error, malformed body). ``kind`` becomes the span's error.type."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class ChatResult:
    content: str | None
    tool_calls: list[dict[str, Any]]
    finish_reason: str
    tokens_in: int
    tokens_out: int
    model: str
    served_by: str | None = None
    billed_usd: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    response_id: str = ""
    connect_retries: int = 0          # repeats of a connection that never opened (net.send)
    refusals_waited: int = 0          # HTTP 429s waited out before the call was served


class OpenAICompatible:
    """Reads LLM_BASE_URL, LLM_MODEL, LLM_API_KEY, LLM_PROVIDER. Temperature 0.2, max_tokens 700.
    Request usage accounting (OpenRouter: ``usage: {include: true}``).
    Retries: a connection that never opened (``net.send``) and an HTTP 429, neither of which
    reached a model, so neither can double-bill. A failed or slow *response* is never
    repeated: that is the provider's behaviour, kept as the run's error (spec 14.6).
    Free models are paced (module docstring)."""

    def __init__(self, transport: httpx.BaseTransport | None = None, *,
                 connect_attempts: int = net.CONNECT_ATTEMPTS,
                 connect_backoff_s: float = net.BACKOFF_S,
                 refusal_waits_s: Sequence[float] = REFUSAL_WAITS_S,
                 free_interval_s: float = FREE_INTERVAL_S,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        missing = [k for k in ("LLM_BASE_URL", "LLM_MODEL") if not os.environ.get(k)]
        if missing:
            raise ValueError(f"missing environment variables: {', '.join(missing)}")
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.model = os.environ["LLM_MODEL"]
        self.provider = os.environ.get("LLM_PROVIDER") or "openai-compatible"
        key = os.environ.get("LLM_API_KEY") or ""
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        if self.provider == "openrouter":
            headers["X-Title"] = "repo-scout"
        self._http = httpx.Client(timeout=httpx.Timeout(120.0, connect=10.0),
                                  transport=transport, headers=headers)
        self._connect_attempts, self._connect_backoff_s = connect_attempts, connect_backoff_s
        self._refusal_waits = tuple(refusal_waits_s)
        self._sleep = sleep
        self.free = is_free(self.model)
        self._pacer = net.Pacer(free_interval_s, clock=clock, sleep=sleep) if self.free else None
        self.connect_retries = 0             # whole collection: reported at the end
        self.refusals_waited = 0             # whole collection: 429s waited out
        self.refusal_wait_s = 0.0

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "tools": tools,
                                "tool_choice": "auto", "temperature": TEMPERATURE,
                                "max_tokens": MAX_TOKENS}
        if self.provider == "openrouter":
            body["usage"] = {"include": True}       # per-call billed cost in usage.cost
        retries = waited = 0
        for attempt in range(len(self._refusal_waits) + 1):
            if self._pacer is not None:
                self._pacer.wait()
            try:
                r, opened_after = net.send(
                    lambda: self._http.post(f"{self.base_url}/chat/completions", json=body),
                    attempts=self._connect_attempts, backoff_s=self._connect_backoff_s)
            except httpx.HTTPError as exc:
                raise LLMError(type(exc).__name__, f"request to the model failed: {exc}") from exc
            retries += opened_after
            self.connect_retries += opened_after
            if r.status_code != 429 or daily_cap(r) or attempt == len(self._refusal_waits):
                break
            delay = refusal_wait(r, self._refusal_waits[attempt])
            waited += 1
            self.refusals_waited += 1
            self.refusal_wait_s += delay
            self._sleep(delay)
        if r.status_code >= 400:
            what = ("the day's free-model requests are used up (they reset at 00:00 UTC)"
                    if daily_cap(r) else
                    f"still refused after {waited} waits" if r.status_code == 429 else "")
            raise LLMError(f"HTTP{r.status_code}", f"model endpoint returned {r.status_code}"
                                                   f"{f' ({what})' if what else ''}: "
                                                   f"{r.text[:300]}")
        try:
            result = parse_completion(r.json(), self.model)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("MalformedResponse", f"unexpected completion body: {exc}") from exc
        result.connect_retries = retries
        result.refusals_waited = waited
        return result

    def free_calls_left(self) -> int | None:
        """The free-model calls the OpenRouter account has left today, or None when that does
        not apply (a paid model, another provider) or can't be read. ``GET /key`` is free.
        Called between runs, outside any span, so Sentry's httpx integration records nothing."""
        if not self.free or self.provider != "openrouter":
            return None
        try:
            r = self._http.get(f"{self.base_url}/key", timeout=15.0)
            data = r.json().get("data") or {}
            left = (data.get("free_model_daily_requests") or {}).get("remaining")
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        if isinstance(left, bool) or not isinstance(left, (int, float)):
            return None
        return int(left)

    def close(self) -> None:
        self._http.close()


def parse_completion(d: dict[str, Any], requested_model: str) -> ChatResult:
    """OpenAI-format completion → ChatResult. Reads OpenRouter's ``provider`` (the host that
    served the call) and ``usage.cost`` (the billed amount, USD) when present."""
    if "error" in d and not d.get("choices"):
        raise ValueError(f"error body: {str(d['error'])[:200]}")
    choice = d["choices"][0]
    msg = choice.get("message") or {}
    usage = d.get("usage") or {}
    billed = usage.get("cost")
    billed_f = float(billed) if isinstance(billed, (int, float)) and math.isfinite(billed) else None
    tool_calls = [_string_arguments(tc) for tc in msg.get("tool_calls") or []
                  if isinstance(tc, dict)]
    return ChatResult(
        content=msg.get("content") if isinstance(msg.get("content"), str) else None,
        tool_calls=tool_calls,
        finish_reason=str(choice.get("finish_reason") or ("tool_calls" if tool_calls else "stop")),
        tokens_in=int(usage.get("prompt_tokens") or 0),
        tokens_out=int(usage.get("completion_tokens") or 0),
        model=str(d.get("model") or requested_model),
        served_by=d.get("provider") if isinstance(d.get("provider"), str) else None,
        billed_usd=billed_f,
        raw=d,
        response_id=str(d.get("id") or ""),
    )


def _string_arguments(tc: dict[str, Any]) -> dict[str, Any]:
    """Some OpenAI-compatible servers send ``function.arguments`` as an object. Keep the
    standard JSON-string form, so the history sent back on the next turn is valid too."""
    fn = tc.get("function")
    if isinstance(fn, dict) and isinstance(fn.get("arguments"), (dict, list)):
        return {**tc, "function": {**fn, "arguments": json.dumps(fn["arguments"])}}
    return tc


# ------------------------------------------------------------------ offline fake
class Scripted:
    """Offline fake. ``plan`` is a list of ChatResult to return in order; raises when exhausted.

    A plan entry may also be an ``Exception`` instance, raised in its turn (a provider crash).
    """

    def __init__(self, plan: Sequence[ChatResult | Exception], provider: str = "scripted") -> None:
        self._plan = list(plan)
        self._i = 0
        self.provider = provider
        first = next((p for p in self._plan if isinstance(p, ChatResult)), None)
        self.model = first.model if first else "scripted"

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult:
        if self._i >= len(self._plan):
            raise LLMError("PlanExhausted", f"scripted plan has only {len(self._plan)} turns")
        item = self._plan[self._i]
        self._i += 1
        if isinstance(item, Exception):
            raise item
        return item


def tool_call(name: str, arguments: dict[str, Any], call_id: str) -> dict[str, Any]:
    """An OpenAI-format tool call, for scripted plans and tests."""
    return {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}
