"""Semantic outcome of a tool call, and the terminal outcome of a run.

Spec 6.1 (tools) and 6.2 (terminal). Pure functions: attributes in, string out.

Design notes:
* Sentry marks a tool span failed only when the tool raises. A tool that
  returns GitHub's ``{"message": "Not Found"}`` body has status ok. Parline must
  call that ``notfound``, or the path and the ledger are wrong.
* Rules are ordered; the first match wins. Keep them inspectable: no LLM, no
  learned model, no network.
* Regex word boundaries apply at the START of a keyword only, so exception
  class names (``RateLimited``, ``TimeoutException``, ``NotFound``) match. A camelCase
  hump also starts a word, so ``ConnectTimeout``, ``ReadTimeout`` and ``RepoNotFound``
  match too (a refinement of spec 6.1's wording, same intent).

Two deliberate guards against inventing failures (absence of evidence is not
evidence of failure):
* A tool span with no result attribute at all (instrumentation that does not
  record results) is ``ok`` unless a status or HTTP rule says otherwise. A
  recorded empty result (``null``, ``[]``, ...) is ``empty``.
* A model span with no output-messages attribute (Sentry integrations omit
  them unless ``send_default_pii`` is on) takes its terminal from the finish
  reason; it is not ``silent``.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any

from .. import conventions as C
from ..config import ToolClassifier

log = logging.getLogger("parline")

_OK_STATUSES = frozenset({"", "ok", "unset"})
_MAX_TEXT = 2000            # bound regex work on huge tool results
_EMPTY_LIST_KEYS = ("items", "results", "data", "hits", "records", "rows")
_COUNT_KEYS = ("total_count", "count")
_STATUS_KEYS = ("status", "status_code", "code")
_ERROR_KEYS = ("error", "errors", "exception")
_GITHUB_ERROR_KEYS = frozenset({"message", "documentation_url", "status"})
_ERROR_PREFIXES = ("error", "exception", "traceback", "<!doctype html", "<html")
_TOOLCALL_FINISH = ("tool_calls", "tool_call", "tool_use", "function_call")
_TRUNCATED_FINISH = ("length", "max_tokens")

_SEP = r"[\s_-]*"
# A keyword starts a word: after a non-word character, or at a camelCase hump (lower → upper,
# compared case-sensitively), so ``ConnectTimeout``/``ReadTimeout`` match like
# ``TimeoutException`` does. Spec 6.1 says "word boundaries at the start only" so that
# exception names match; httpx's two commonest timeouts need the hump to fit that intent.
_START = r"(?:\b|(?-i:(?<=[a-z])(?=[A-Z])))"
# Order matters: first match wins (spec 6.1 keyword rules).
_KEYWORD_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (outcome, re.compile("|".join(rf"{_START}{p}" for p in patterns), re.IGNORECASE))
    for outcome, patterns in (
        ("ratelimit", (f"rate{_SEP}limit", f"too{_SEP}many{_SEP}requests", "429",
                       f"quota{_SEP}exceeded")),
        ("timeout", (f"time{_SEP}out", f"timed{_SEP}out", f"deadline{_SEP}exceeded")),
        ("notfound", (f"not{_SEP}found", "404", f"no{_SEP}such", f"does{_SEP}not{_SEP}exist",
                      f"unknown{_SEP}(?:repo|repository|user|id)")),
        ("denied", ("forbidden", "unauthori[sz]ed", f"permission{_SEP}denied", "401", "403",
                    f"bad{_SEP}credentials")),
        ("invalid", ("invalid", "validation", f"missing{_SEP}required", "schema",
                     "unprocessable", "422", f"bad{_SEP}request", "400")),
    )
)
_RATELIMIT_RE = _KEYWORD_RULES[0][1]


def status_ok(status: object) -> bool:
    """True for a span status that means success (``ok``, ``unset``, missing)."""
    return status is None or (isinstance(status, str) and status.lower() in _OK_STATUSES)


def parse_result(raw: Any) -> Any:
    """Best-effort JSON parse of a tool result.

    dict/list → unchanged. bytes → decoded UTF-8 (replace errors). A string that
    starts with ``{``, ``[`` or ``"``, or is ``null``/``true``/``false``, is parsed
    if valid JSON, else returned as the string. Anything else → unchanged.
    """
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode("utf-8", "replace")
    if isinstance(raw, str):
        s = raw.strip()
        if s[:1] in ("{", "[", '"') or s in ("null", "true", "false"):
            try:
                return json.loads(s)
            except ValueError:
                return raw
    return raw


def outcome_from_http(status_code: int, body_text: str = "") -> str | None:
    """Rule 2. None for status < 400.

    404 notfound · 429 ratelimit · 401/403 denied (ratelimit if body mentions a
    rate limit) · 400/422 invalid · 408/504 timeout · other ≥400 error.
    """
    if status_code < 400:
        return None
    if status_code == 404:
        return "notfound"
    if status_code == 429:
        return "ratelimit"
    if status_code in (401, 403):
        return "ratelimit" if _RATELIMIT_RE.search(body_text[:_MAX_TEXT]) else "denied"
    if status_code in (400, 422):
        return "invalid"
    if status_code in (408, 504):
        return "timeout"
    return "error"


def outcome_from_text(text: str) -> str | None:
    """Keyword rules in order: ratelimit, timeout, notfound, denied, invalid.
    None if no keyword matches."""
    head = text[:_MAX_TEXT]
    for outcome, pattern in _KEYWORD_RULES:
        if pattern.search(head):
            return outcome
    return None


def is_empty(value: Any) -> bool:
    """Rule 6: None, "", "null", "[]", "{}", empty list/dict, or a dict whose
    items/results/data/hits/records/rows list is empty, or total_count/count == 0."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() in ("", "null", "[]", "{}")
    if isinstance(value, (list, tuple, dict)) and len(value) == 0:
        return True
    if isinstance(value, dict):
        for key in _EMPTY_LIST_KEYS:
            if isinstance(value.get(key), list) and not value[key]:
                return True
        for key in _COUNT_KEYS:
            if _as_number(value.get(key)) == 0:
                return True
    return False


def error_shaped(value: Any) -> str | None:
    """Rules 4–5: an outcome if a *successful* payload is really an error body, else None.

    Error-shaped objects: numeric status/status_code/code ≥ 400 (map like rule 2);
    ok == False or success == False; non-empty error/errors/exception key; keys
    ⊆ {message, documentation_url, status} with a message. Error-shaped strings
    start with error/exception/traceback/<!doctype html/<html. Default "error".
    Note: a "detail" key alone is NOT an error (many APIs use it for data).

    Only codes in 400–599 count as HTTP-like: a domain field such as
    ``{"code": 94107}`` is data, not a server error.
    """
    if isinstance(value, dict):
        for key in _STATUS_KEYS:
            code = _as_int(value.get(key))
            if code is not None and 400 <= code <= 599:
                return outcome_from_http(code, _text(value))
        if value.get("ok") is False or value.get("success") is False:
            return outcome_from_text(_text(value)) or "error"
        for key in _ERROR_KEYS:
            if value.get(key):
                return outcome_from_text(_text(value[key])) or "error"
        if "message" in value and set(value) <= _GITHUB_ERROR_KEYS:
            return outcome_from_text(_text(value["message"])) or "error"
        return None
    if isinstance(value, str):
        head = value.lstrip()[:_MAX_TEXT]
        if head.lower().startswith(_ERROR_PREFIXES):
            return outcome_from_text(head) or "error"
    return None


def classify_tool(attrs: Mapping[str, Any], status: str | None,
                  custom: Mapping[str, ToolClassifier] | None = None) -> str:
    """Outcome of one ``gen_ai.execute_tool`` span (spec 6.1, rules 1–7 in order).

    ``status`` is the span status (``ok``/``unset`` count as ok). Always returns
    one of ``conventions.OUTCOMES``; never raises on odd input.
    """
    try:
        return _classify_tool(attrs, status, custom)
    except Exception:  # a bug here must not become a crash in the host app
        log.debug("parline: tool classification failed", exc_info=True)
        return "ok" if status_ok(status) else "error"


def _classify_tool(attrs: Mapping[str, Any], status: str | None,
                   custom: Mapping[str, ToolClassifier] | None) -> str:
    tool = str(attrs.get(C.IN_TOOL_NAME) or "")
    has_result = C.IN_TOOL_RESULT in attrs
    raw = attrs.get(C.IN_TOOL_RESULT)
    parsed = parse_result(raw)

    # Rule 1: a custom classifier for this tool. None (or junk) falls through.
    if custom and tool in custom:
        try:
            verdict = custom[tool](tool, parsed, attrs)
        except Exception:
            log.warning("parline: custom classifier for %r raised; using the generic rules",
                        tool, exc_info=True)
            verdict = None
        if verdict in C.OUTCOMES:
            return str(verdict)
        if verdict is not None:
            log.warning("parline: custom classifier for %r returned %r, not one of %s",
                        tool, verdict, C.OUTCOMES)

    # Rule 2: the HTTP status the tool saw.
    http = _as_int(attrs.get(C.IN_HTTP_STATUS))
    if http is not None:
        by_http = outcome_from_http(http, _text(raw))
        if by_http:
            return by_http

    # Rule 3: the span itself failed (the tool raised).
    if not status_ok(status):
        hint = " ".join(_text(x) for x in (attrs.get(C.IN_ERROR_TYPE),
                                            attrs.get(C.IN_STATUS_MESSAGE), raw) if x)
        return outcome_from_text(hint) or "error"

    # Rules 4–5: a "successful" payload that is really an error body.
    shaped = error_shaped(parsed)
    if shaped:
        return shaped

    # Rule 6: a recorded but empty result. No result attribute at all is not evidence.
    if has_result and is_empty(parsed):
        return "empty"

    # Rule 7.
    return "ok"


def terminal_outcome(attrs: Mapping[str, Any], status: str | None) -> str:
    """Outcome of a model span, used for the run's LAST model span (spec 6.2).

    crash (status not ok) · truncated (finish reason length/max_tokens) ·
    toolcall (output contains a tool_call part) · silent (no text) · answer.
    Output messages follow Sentry's ``[{role, parts:[{type, content|name}]}]`` shape,
    as a list or a JSON string. OpenAI-style ``{content, tool_calls}`` messages are
    read too. With no output messages recorded, the finish reason decides.
    """
    if not status_ok(status):
        return "crash"
    reasons = _finish_reasons(attrs.get(C.IN_FINISH_REASONS))
    if any(t in r for r in reasons for t in _TRUNCATED_FINISH):
        return "truncated"
    if C.IN_OUTPUT_MESSAGES not in attrs or attrs.get(C.IN_OUTPUT_MESSAGES) is None:
        return "toolcall" if any(t in r for r in reasons for t in _TOOLCALL_FINISH) else "answer"

    text, calls = _read_output(parse_result(attrs.get(C.IN_OUTPUT_MESSAGES)))
    if calls:
        return "toolcall"
    if not text.strip():
        return "silent"
    return "answer"


# ----------------------------------------------------------------- helpers
def _read_output(out: Any) -> tuple[str, int]:
    """(concatenated text, number of tool calls) from output messages in any common shape."""
    if isinstance(out, str):
        return out, 0
    messages: Iterable[Any] = out if isinstance(out, list) else [out] if isinstance(out, dict) \
        else []
    text: list[str] = []
    calls = 0
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        parts = msg.get("parts")
        if isinstance(parts, list):
            for part in parts:
                if not isinstance(part, dict):
                    continue
                kind = part.get("type")
                if kind == "text":
                    text.append(str(part.get("content") or ""))
                elif kind == "tool_call":
                    calls += 1
        content = msg.get("content")
        if isinstance(content, str):
            text.append(content)
        tool_calls = msg.get("tool_calls")
        if isinstance(tool_calls, list):
            calls += len(tool_calls)
    return "".join(text), calls


def _finish_reasons(raw: Any) -> list[str]:
    value = parse_result(raw)
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [str(v).lower() for v in value if v is not None]


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _text(value: Any) -> str:
    """A bounded text rendering of any value, for keyword rules."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value[:_MAX_TEXT]
    if isinstance(value, (bytes, bytearray)):
        return bytes(value[:_MAX_TEXT]).decode("utf-8", "replace")
    try:
        return json.dumps(value, ensure_ascii=False, default=str)[:_MAX_TEXT]
    except (TypeError, ValueError):
        return str(value)[:_MAX_TEXT]
