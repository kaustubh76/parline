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
* A model span that recorded no reply (no ``gen_ai.output.messages``, no
  ``gen_ai.response.text`` or ``gen_ai.response.tool_calls``: output collection
  is off) takes its terminal from the finish reason; it is not ``silent``.

Sentry's own AI integrations disagree on where the reply goes: Anthropic and
Pydantic AI write ``gen_ai.output.messages``; OpenAI, OpenAI Agents, LangChain,
LiteLLM and Google GenAI write ``gen_ai.response.text`` and
``gen_ai.response.tool_calls``. ``read_reply`` reads all of them, so a run's
ending is the same whichever integration recorded it.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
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
# sentry-sdk 3.1's OpenAI integration dumps the reply message with missing values as the
# string "None" ({"content": "None", "tool_calls": "None", ...}); JSON writers use null
_NONE_TEXT = frozenset({"none", "null"})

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


@dataclass(frozen=True)
class Reply:
    """What a model span recorded about the model's reply."""
    text: str
    calls: tuple[str, ...]          # requested tool names; "" where the span omits the name


def read_reply(attrs: Mapping[str, Any]) -> Reply | None:
    """The reply a model (or agent) span recorded, from whichever attribute holds it.

    ``gen_ai.output.messages`` wins: Sentry's ``[{role, parts:[{type, content|name}]}]``
    shape or OpenAI-style ``{content, tool_calls}`` messages, as a list or a JSON string.
    Otherwise ``gen_ai.response.tool_calls`` and ``gen_ai.response.text``, as Sentry's OpenAI,
    OpenAI Agents, LangChain, LiteLLM and Google GenAI integrations write them (a string, a
    list of strings, or a dumped message). None when the span recorded no reply at all, for
    example with output collection turned off: absence of a reply is not an empty reply.
    """
    raw = attrs.get(C.IN_OUTPUT_MESSAGES)
    if raw is not None:
        text, calls = _read_output(parse_result(raw))
        return Reply(text, tuple(calls))
    raw_calls, raw_text = attrs.get(C.IN_RESPONSE_TOOL_CALLS), attrs.get(C.IN_RESPONSE_TEXT)
    if raw_calls is None and raw_text is None:
        return None
    names = _call_names(parse_result(raw_calls))
    text, more = _read_response_text(parse_result(raw_text))
    return Reply(text, tuple(names + more))


def terminal_outcome(attrs: Mapping[str, Any], status: str | None,
                     handoff_prefixes: Iterable[str] = C.HANDOFF_PREFIXES) -> str:
    """Outcome of a model span, used for the run's LAST model span (spec 6.2).

    crash (status not ok) · truncated (finish reason length/max_tokens) ·
    handoff (it only asks for handoff tools, ``transfer_to_*`` by default) ·
    toolcall (it asks for any other tool) · silent (no text) · answer.
    The reply comes from ``read_reply``. With no reply recorded, the finish reason decides,
    and no finish reason means ``answer``.
    """
    if not status_ok(status):
        return "crash"
    reasons = _finish_reasons(attrs.get(C.IN_FINISH_REASONS))
    if any(t in r for r in reasons for t in _TRUNCATED_FINISH):
        return "truncated"
    reply = read_reply(attrs)
    if reply is None:
        return "toolcall" if any(t in r for r in reasons for t in _TOOLCALL_FINISH) else "answer"
    if reply.calls:
        prefixes = tuple(p for p in handoff_prefixes if p)
        if prefixes and all(name.startswith(prefixes) for name in reply.calls):
            return "handoff"
        return "toolcall"
    if not reply.text.strip():
        return "silent"
    return "answer"


def recorded_empty_output(attrs: Mapping[str, Any]) -> bool:
    """True when a span recorded an output and it is empty: no text, no tool call.

    For agent spans: the OpenAI Agents SDK integration records the run's final output on the
    ``invoke_agent`` span even when the last model span recorded nothing.
    """
    reply = read_reply(attrs)
    return reply is not None and not reply.calls and not reply.text.strip()


# ----------------------------------------------------------------- helpers
def _read_output(out: Any) -> tuple[str, list[str]]:
    """(concatenated text, requested tool names) from output messages in any common shape."""
    if isinstance(out, str):
        return out, []
    messages: Iterable[Any] = out if isinstance(out, list) else [out] if isinstance(out, dict) \
        else []
    text: list[str] = []
    calls: list[str] = []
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
                    calls.append(str(part.get("name") or ""))
        content = msg.get("content")
        if isinstance(content, str):
            text.append(content)
        tool_calls = msg.get("tool_calls")
        if isinstance(tool_calls, list):
            calls.extend(_call_name(c) for c in tool_calls)
    return "".join(text), calls


def _read_response_text(value: Any) -> tuple[str, list[str]]:
    """(text, tool names) from ``gen_ai.response.text``: a string, a list of strings, or a
    dumped message (OpenAI Chat Completions, missing values as the string "None")."""
    items: list[Any] = value if isinstance(value, list) else [value]
    text: list[str] = []
    calls: list[str] = []
    for item in items:
        if isinstance(item, str):
            if not _is_none_text(item):
                text.append(item)
        elif isinstance(item, dict):
            for key in ("content", "text"):
                part = item.get(key)
                if isinstance(part, str) and not _is_none_text(part):
                    text.append(part)
            calls.extend(_call_names(item.get("tool_calls")))
            if isinstance(item.get("parts"), list):
                more_text, more_calls = _read_output([{"parts": item["parts"]}])
                text.append(more_text)
                calls.extend(more_calls)
    return "".join(text), calls


def _call_names(value: Any) -> list[str]:
    """Tool names from a tool-call list, or one call an SDK unpacked from a one-item list."""
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []                    # None, or "None" where the SDK wrote a missing value
    return [_call_name(c) for c in value if c is not None and not _is_none_text(c)]


def _call_name(call: Any) -> str:
    """``{"name": ...}`` (Agents, LangChain, Anthropic, Google) or
    ``{"function": {"name": ...}}`` (OpenAI Chat Completions); "" when there is none."""
    if not isinstance(call, dict):
        return ""
    fn = call.get("function")
    name = call.get("name") or (fn.get("name") if isinstance(fn, dict) else None)
    return str(name) if name else ""


def _is_none_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip().lower() in _NONE_TEXT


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
