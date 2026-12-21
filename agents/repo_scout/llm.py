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
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx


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


class OpenAICompatible:
    """Reads LLM_BASE_URL, LLM_MODEL, LLM_API_KEY, LLM_PROVIDER. Temperature 0.2, max_tokens 700.
    Request usage accounting (OpenRouter: ``usage: {include: true}``).
    Retries: none (see tools.py)."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        raise NotImplementedError

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult:
        raise NotImplementedError


class Scripted:
    """Offline fake. ``plan`` is a list of ChatResult to return in order; raises when exhausted."""

    def __init__(self, plan: list[ChatResult], provider: str = "scripted") -> None:
        raise NotImplementedError

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult:
        raise NotImplementedError
