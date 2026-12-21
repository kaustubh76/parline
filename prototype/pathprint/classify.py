"""Deterministic outcome classification for gen_ai spans.

Sentry marks a tool span as failed only when the tool raises. Pathprint needs a
finer, *semantic* outcome per step so that two runs which took the same route
with the same results get the same fingerprint. No LLM is involved: every rule
here is a cheap, inspectable check on the span the SDK is already sending.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, Mapping, Optional

# Outcome vocabulary. Kept deliberately small: every extra value multiplies the
# number of distinct paths (and therefore Sentry issues).
OK = "ok"
EMPTY = "empty"          # call "succeeded" but returned nothing usable
NOT_FOUND = "notfound"   # 404-shaped answer, usually a guessed identifier
RATE_LIMIT = "ratelimit"
DENIED = "denied"        # 401/403 that is not a rate limit
INVALID = "invalid"      # bad arguments / schema / validation
TIMEOUT = "timeout"
ERROR = "error"          # anything else that failed

FAILED = {EMPTY, NOT_FOUND, RATE_LIMIT, DENIED, INVALID, TIMEOUT, ERROR}

_NOT_FOUND_RE = re.compile(r"(\bnot[\s_-]*found|\b404\b|\bno such\b|does not exist|unknown[\s_-]*(repo|repository|user|id))", re.I)
_RATE_RE = re.compile(r"(\brate[\s_-]*limit|too many requests|\b429\b|quota exceeded|secondary rate)", re.I)
_DENIED_RE = re.compile(r"(\bforbidden|\bunauthori[sz]ed|permission[\s_-]*denied|\b401\b|\b403\b|bad credentials)", re.I)
_INVALID_RE = re.compile(r"(\binvalid|validation|missing required|\bschema|unprocessable|\b422\b|bad[\s_-]*request|\b400\b)", re.I)
_TIMEOUT_RE = re.compile(r"(time[\s_-]*out|timed out|deadline[\s_-]*exceeded)", re.I)
_ERROR_KEYS = ("error", "errors", "exception")

ToolClassifier = Callable[[str, Any, Mapping[str, Any]], Optional[str]]


def _attr(attrs: Mapping[str, Any], *keys: str) -> Any:
    for k in keys:
        if k in attrs and attrs[k] is not None:
            return attrs[k]
    return None


def _parse(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", "replace")
    if isinstance(raw, str):
        s = raw.strip()
        if s[:1] in "[{\"" or s in ("null", "true", "false"):
            try:
                return json.loads(s)
            except ValueError:
                return raw
    return raw


def _is_empty(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip() in ("", "null", "None", "[]", "{}")
    if isinstance(v, (list, tuple, dict)):
        if len(v) == 0:
            return True
        if isinstance(v, dict):
            # {"items": [], "total_count": 0} and friends
            for key in ("items", "results", "data", "hits", "records", "rows"):
                if key in v and isinstance(v[key], list) and not v[key]:
                    return True
            if v.get("total_count") == 0 or v.get("count") == 0:
                return True
    return False


def _text_outcome(text: str) -> Optional[str]:
    if _RATE_RE.search(text):
        return RATE_LIMIT
    if _TIMEOUT_RE.search(text):
        return TIMEOUT
    if _NOT_FOUND_RE.search(text):
        return NOT_FOUND
    if _DENIED_RE.search(text):
        return DENIED
    if _INVALID_RE.search(text):
        return INVALID
    return None


def _error_shaped(v: Any) -> Optional[str]:
    """Return an outcome if a *successful* payload is really an error body."""
    if isinstance(v, dict):
        status = v.get("status") or v.get("status_code") or v.get("code")
        if isinstance(status, str) and status.isdigit():
            status = int(status)
        if isinstance(status, int) and status >= 400:
            return {404: NOT_FOUND, 429: RATE_LIMIT, 401: DENIED, 403: DENIED,
                    400: INVALID, 422: INVALID, 408: TIMEOUT, 504: TIMEOUT}.get(status, ERROR)
        if v.get("ok") is False or v.get("success") is False:
            msg = json.dumps(v)[:500]
            return _text_outcome(msg) or ERROR
        for key in _ERROR_KEYS:
            if key in v and v[key]:
                return _text_outcome(json.dumps(v[key])[:500]) or ERROR
        # GitHub-style {"message": "Not Found", "documentation_url": ...}
        if set(v.keys()) <= {"message", "documentation_url", "status"} and "message" in v:
            return _text_outcome(str(v["message"])) or ERROR
    if isinstance(v, str):
        head = v.strip()[:300]
        if head.lower().startswith(("error", "exception", "traceback", "<!doctype html", "<html")):
            return _text_outcome(head) or ERROR
    return None


def classify_tool(attrs: Mapping[str, Any], status: Optional[str],
                  custom: Optional[Dict[str, ToolClassifier]] = None) -> str:
    """Outcome of one ``gen_ai.execute_tool`` span."""
    tool = str(_attr(attrs, "gen_ai.tool.name") or "unknown")
    raw = _attr(attrs, "gen_ai.tool.call.result", "gen_ai.tool.output")
    parsed = _parse(raw)

    if custom and tool in custom:
        verdict = custom[tool](tool, parsed, attrs)
        if verdict:
            return verdict

    if status and status not in ("ok", "unset"):
        hint = " ".join(str(x) for x in (
            _attr(attrs, "error.type"), _attr(attrs, "sentry.status.message"), raw) if x)
        return _text_outcome(hint[:800]) or ERROR

    shaped = _error_shaped(parsed)
    if shaped:
        return shaped
    if raw is not None and _is_empty(parsed):
        return EMPTY
    return OK


def final_outcome(attrs: Mapping[str, Any], status: Optional[str]) -> str:
    """Outcome of the last model call in a run: did the agent actually answer?"""
    if status and status not in ("ok", "unset"):
        return "crash"
    reasons = str(_attr(attrs, "gen_ai.response.finish_reasons") or "")
    if "length" in reasons or "max_tokens" in reasons:
        return "truncated"
    out = _parse(_attr(attrs, "gen_ai.output.messages"))
    text = ""
    calls = 0
    if isinstance(out, list):
        for msg in out:
            for part in (msg.get("parts") or []) if isinstance(msg, dict) else []:
                if part.get("type") == "text":
                    text += str(part.get("content") or "")
                elif part.get("type") == "tool_call":
                    calls += 1
    elif isinstance(out, str):
        text = out
    if calls:
        return "toolcall"
    if not text.strip():
        return "silent"
    return "answer"
