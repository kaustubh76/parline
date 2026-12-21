"""Semantic outcome of a tool call, and the terminal outcome of a run.

Spec 6.1 (tools) and 6.2 (terminal). Pure functions: attributes in, string out.

Design notes:
* Sentry marks a tool span failed only when the tool raises. A tool that
  returns GitHub's ``{"message": "Not Found"}`` body has status ok. Parline must
  call that ``notfound``, or the path and the ledger are wrong.
* Rules are ordered; the first match wins. Keep them inspectable: no LLM, no
  learned model, no network.
* Regex word boundaries apply at the START of a keyword only, so exception
  class names (``RateLimited``, ``TimeoutException``, ``NotFound``) match.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..config import ToolClassifier


def parse_result(raw: Any) -> Any:
    """Best-effort JSON parse of a tool result.

    dict/list → unchanged. bytes → decoded UTF-8 (replace errors). A string that
    starts with ``{``, ``[`` or ``"``, or is ``null``/``true``/``false``, is parsed
    if valid JSON, else returned as the string. Anything else → unchanged.
    """
    raise NotImplementedError("classify.parse_result: spec 6.1")


def outcome_from_http(status_code: int, body_text: str = "") -> str | None:
    """Rule 2. None for status < 400.

    404 notfound · 429 ratelimit · 401/403 denied (ratelimit if body mentions a
    rate limit) · 400/422 invalid · 408/504 timeout · other ≥400 error.
    """
    raise NotImplementedError("classify.outcome_from_http: spec 6.1 rule 2")


def outcome_from_text(text: str) -> str | None:
    """Keyword rules in order: ratelimit, timeout, notfound, denied, invalid.
    None if no keyword matches."""
    raise NotImplementedError("classify.outcome_from_text: spec 6.1 keyword rules")


def is_empty(value: Any) -> bool:
    """Rule 6: None, "", "null", "[]", "{}", empty list/dict, or a dict whose
    items/results/data/hits/records/rows list is empty, or total_count/count == 0."""
    raise NotImplementedError("classify.is_empty: spec 6.1 rule 6")


def error_shaped(value: Any) -> str | None:
    """Rules 4–5: an outcome if a *successful* payload is really an error body, else None.

    Error-shaped objects: numeric status/status_code/code ≥ 400 (map like rule 2);
    ok == False or success == False; non-empty error/errors/exception key; keys
    ⊆ {message, documentation_url, status} with a message. Error-shaped strings
    start with error/exception/traceback/<!doctype html/<html. Default "error".
    Note: a "detail" key alone is NOT an error (many APIs use it for data).
    """
    raise NotImplementedError("classify.error_shaped: spec 6.1 rules 4-5")


def classify_tool(attrs: Mapping[str, Any], status: str | None,
                  custom: Mapping[str, ToolClassifier] | None = None) -> str:
    """Outcome of one ``gen_ai.execute_tool`` span (spec 6.1, rules 1–7 in order).

    ``status`` is the span status (``ok``/``unset`` count as ok). Always returns
    one of ``conventions.OUTCOMES``; never raises on odd input.
    """
    raise NotImplementedError("classify.classify_tool: spec 6.1")


def terminal_outcome(attrs: Mapping[str, Any], status: str | None) -> str:
    """Outcome of a model span, used for the run's LAST model span (spec 6.2).

    crash (status not ok) · truncated (finish reason length/max_tokens) ·
    toolcall (output contains a tool_call part) · silent (no text) · answer.
    Output messages follow Sentry's ``[{role, parts:[{type, content|name}]}]`` shape,
    as a list or a JSON string.
    """
    raise NotImplementedError("classify.terminal_outcome: spec 6.2")
