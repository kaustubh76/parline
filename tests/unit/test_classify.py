"""Spec 6.1 / 6.2. Every case here came from a real tool result or a real bug."""

import json

import pytest

from parline.path.classify import (
    classify_tool,
    error_shaped,
    is_empty,
    outcome_from_http,
    outcome_from_text,
    parse_result,
    terminal_outcome,
)

pytestmark = pytest.mark.unit


def attrs(result=None, http=None, error_type=None, tool="t"):
    a = {"gen_ai.tool.name": tool}
    if result is not None:
        a["gen_ai.tool.call.result"] = result if isinstance(result, str) else json.dumps(result)
    if http is not None:
        a["http.response.status_code"] = http
    if error_type:
        a["error.type"] = error_type
    return a


@pytest.mark.parametrize("code,body,expected", [
    (200, "", None), (404, "", "notfound"), (429, "", "ratelimit"), (401, "", "denied"),
    (403, "", "denied"), (403, "API rate limit exceeded for 1.2.3.4", "ratelimit"),
    (400, "", "invalid"), (422, "", "invalid"), (408, "", "timeout"), (504, "", "timeout"),
    (500, "", "error"), (502, "", "error"),
])
def test_http_status_map(code, body, expected):
    assert outcome_from_http(code, body) == expected


@pytest.mark.parametrize("text,expected", [
    ("RateLimited: slow down", "ratelimit"), ("429 Too Many Requests", "ratelimit"),
    ("quota exceeded for project", "ratelimit"), ("httpx.TimeoutException", "timeout"),
    ("TimeoutException: read", "timeout"), ("request timed out", "timeout"),
    ("NotFound", "notfound"), ("No such file", "notfound"), ("unknown repo foo/bar", "notfound"),
    ("Bad credentials", "denied"), ("permission denied", "denied"),
    ("ValidationError: missing required field", "invalid"), ("all good", None),
    # camelCase humps start a word too: httpx's commonest timeouts
    ("httpx.ConnectTimeout", "timeout"), ("ReadTimeout: slow", "timeout"),
    ("RepoNotFound", "notfound"), ("GitHubRateLimited", "ratelimit"),
    # ...but a keyword buried in a lowercase word still does not match
    ("lifetimeout", None), ("cannotfoundation", None), ("CANNOTFOUND", None),
])
def test_keyword_rules_start_anchored(text, expected):
    assert outcome_from_text(text) == expected


def test_keyword_order_ratelimit_beats_notfound():
    assert outcome_from_text("404 not found (rate limit hit)") == "ratelimit"


@pytest.mark.parametrize("value", [None, "", "null", "[]", "{}", [], {}, {"items": []},
                                   {"total_count": 0, "items": []}, {"results": [], "next": None}])
def test_empty(value):
    assert is_empty(value)


@pytest.mark.parametrize("value", [{"items": [1]}, [0], "0", {"detail": "a repo"}, {"count": 3}])
def test_not_empty(value):
    assert not is_empty(value)


@pytest.mark.parametrize("value,expected", [
    ({"message": "Not Found", "documentation_url": "https://docs.github.com", "status": "404"}, "notfound"),
    ({"message": "Bad credentials", "documentation_url": "x"}, "denied"),
    ({"status": 429}, "ratelimit"), ({"code": 500, "data": 1}, "error"),
    ({"ok": False, "reason": "nope"}, "error"), ({"success": False}, "error"),
    ({"error": "invalid query"}, "invalid"), ({"errors": [{"msg": "x"}]}, "error"),
    ("Traceback (most recent call last): ...", "error"), ("<!DOCTYPE html><html>", "error"),
    ({"detail": "the repo is archived"}, None), ({"tag_name": "v1.2.0"}, None),
])
def test_error_shaped(value, expected):
    assert error_shaped(value) == expected


def test_parse_result_is_lenient():
    assert parse_result('{"a": 1}') == {"a": 1}
    assert parse_result("[1]") == [1]
    assert parse_result("{not json") == "{not json"
    assert parse_result(b'{"a": 1}') == {"a": 1}
    assert parse_result("plain text") == "plain text"


# --------------------------------------------------------- full rule order
def test_rule1_custom_classifier_wins():
    custom = {"t": lambda name, result, a: "empty"}
    assert classify_tool(attrs({"tag_name": "v1"}), "ok", custom) == "empty"


def test_rule1_custom_returning_none_falls_through():
    custom = {"t": lambda name, result, a: None}
    assert classify_tool(attrs({"tag_name": "v1"}), "ok", custom) == "ok"


def test_rule2_http_status_closes_the_keywordless_403_gap():
    body = {"message": "access to this repository is not enabled"}
    assert classify_tool(attrs(body, http=403), "ok") == "denied"


def test_rule3_failed_span_uses_exception_name():
    assert classify_tool(attrs(error_type="RateLimited"), "internal_error") == "ratelimit"
    assert classify_tool(attrs(error_type="ValueError"), "internal_error") == "error"


def test_rule4_github_not_found_body_with_status_ok_is_notfound():
    # The v1 hidden failure: HTTP 200 from the tool layer, GitHub's error body, span ok.
    body = {"message": "Not Found", "documentation_url": "https://docs.github.com/rest", "status": "404"}
    assert classify_tool(attrs(body), "ok") == "notfound"


def test_rule6_empty_search():
    assert classify_tool(attrs({"total_count": 0, "items": []}), "ok") == "empty"


def test_rule7_ok():
    assert classify_tool(attrs({"tag_name": "v0.9.1"}, http=200), "ok") == "ok"
    assert classify_tool(attrs({"tag_name": "v0.9.1"}), "unset") == "ok"


def test_never_raises_on_garbage():
    for a in ({}, {"gen_ai.tool.call.result": object()}, attrs("\x00\xff"),
              {"http.response.status_code": "not a number"}):
        assert classify_tool(a, None) in {"ok", "empty", "notfound", "ratelimit", "denied",
                                          "invalid", "timeout", "error"}


# ------------------------------------------------------------- terminal
def out(parts):
    return {"gen_ai.output.messages": json.dumps([{"role": "assistant", "parts": parts}])}


@pytest.mark.parametrize("a,status,expected", [
    (out([{"type": "text", "content": "v1.2"}]), "ok", "answer"),
    (out([{"type": "tool_call", "name": "x"}]), "ok", "toolcall"),
    (out([]), "ok", "silent"),
    (out([{"type": "text", "content": "   "}]), "ok", "silent"),
    ({**out([{"type": "text", "content": "par"}]), "gen_ai.response.finish_reasons": '["length"]'}, "ok", "truncated"),
    (out([{"type": "text", "content": "x"}]), "internal_error", "crash"),
    ({"gen_ai.output.messages": [{"role": "assistant", "parts": [{"type": "text", "content": "list form"}]}]}, "ok", "answer"),
])
def test_terminal_outcome(a, status, expected):
    assert terminal_outcome(a, status) == expected
