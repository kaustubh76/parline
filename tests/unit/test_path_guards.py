"""Behaviour added beyond the skeleton's contract: guards against inventing failures,
grammar safety of signatures, and robustness of user-supplied classifiers."""

import json

import pytest

from parline.path.classify import classify_tool, error_shaped, terminal_outcome
from parline.path.motifs import analyse
from parline.path.signature import build_signature
from parline.types import Step

pytestmark = pytest.mark.unit


# ------------------------------------------------- absence is not failure
def test_tool_without_recorded_result_is_ok_not_empty():
    assert classify_tool({"gen_ai.tool.name": "t"}, "ok") == "ok"
    assert classify_tool({"gen_ai.tool.name": "t", "gen_ai.tool.call.result": "null"}, "ok") == "empty"


def test_model_without_recorded_output_uses_finish_reason():
    assert terminal_outcome({"gen_ai.response.finish_reasons": '["stop"]'}, "ok") == "answer"
    assert terminal_outcome({"gen_ai.response.finish_reasons": '["tool_calls"]'}, "ok") == "toolcall"
    assert terminal_outcome({"gen_ai.response.finish_reasons": "length"}, "ok") == "truncated"
    assert terminal_outcome({}, "error") == "crash"


def test_openai_shaped_output_messages():
    msg = [{"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]}]
    assert terminal_outcome({"gen_ai.output.messages": json.dumps(msg)}, "ok") == "toolcall"
    msg = [{"role": "assistant", "content": "v1.2.3"}]
    assert terminal_outcome({"gen_ai.output.messages": json.dumps(msg)}, "ok") == "answer"


def test_non_http_codes_are_data():
    assert error_shaped({"code": 94107, "city": "SF"}) is None
    assert error_shaped({"status": "active"}) is None
    assert error_shaped({"code": True}) is None


# ------------------------------------------------ user classifiers
def test_custom_classifier_that_raises_falls_through():
    def boom(name, result, attrs):
        raise RuntimeError("bug in user code")
    a = {"gen_ai.tool.name": "t", "gen_ai.tool.call.result": '{"message": "Not Found"}'}
    assert classify_tool(a, "ok", {"t": boom}) == "notfound"


def test_custom_classifier_with_unknown_outcome_falls_through():
    a = {"gen_ai.tool.name": "t", "gen_ai.tool.call.result": '{"tag_name": "v1"}'}
    assert classify_tool(a, "ok", {"t": lambda *_: "kinda-ok"}) == "ok"


# ------------------------------------------------ signature grammar
def test_hostile_tool_names_cannot_break_the_grammar():
    s = [Step("tool", "a > b|c (x)", "ok", 0, 1, span_id="t0"),
         Step("chat", "m", "answer", 2, 3, span_id="c1")]
    sig = build_signature(s)
    assert sig.count(" > ") == 1 and "|" not in sig and sig.endswith("=>answer")


def test_sub_agent_steps_are_tokens_not_tool_calls():
    s = [Step("agent", "researcher", "ok", 0, 1, span_id="a0"),
         Step("tool", "search", "ok", 1, 2, span_id="t1"),
         Step("chat", "m", "answer", 2, 3, span_id="c2")]
    r = analyse("lead", s)
    assert r.signature == "agent[researcher]:ok > search:ok > =>answer"
    assert r.tool_calls == 1 and r.verdict == "healthy"


def test_retry_loop_needs_one_tool_consecutively():
    def tool(i, name, outcome):
        return Step("tool", name, outcome, float(i), i + 0.5, span_id=f"t{i}")
    alternating = [tool(0, "a", "error"), tool(1, "b", "error"), tool(2, "a", "error"),
                   Step("chat", "m", "answer", 3, 4, span_id="c")]
    assert "retry_loop" not in analyse("x", alternating).motifs
    loop = [tool(0, "a", "error"), tool(1, "a", "error"), tool(2, "a", "ok"),
            Step("chat", "m", "answer", 3, 4, span_id="c")]
    assert "retry_loop" in analyse("x", loop).motifs
