import json

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from pathprint import Pathprint
from pathprint.classify import classify_tool, final_outcome
from pathprint.diff import diff
from pathprint.motifs import analyse
from pathprint.signature import Step, build_signature, path_id


# ---------------------------------------------------------------- classify
@pytest.mark.parametrize("result,status,extra,expected", [
    ('{"message": "Not Found", "documentation_url": "https://docs.github.com"}', "ok", {}, "notfound"),
    ('{"total_count": 0, "items": []}', "ok", {}, "empty"),
    ("[]", "ok", {}, "empty"),
    ('{"message": "API rate limit exceeded for 1.2.3.4"}', "ok", {}, "ratelimit"),
    ('{"error": "invalid owner"}', "ok", {}, "invalid"),
    ('{"tag_name": "v1.0"}', "ok", {}, "ok"),
    ("# README\nhello", "ok", {}, "ok"),
    ("<!DOCTYPE html><title>502 Bad Gateway</title>", "ok", {}, "error"),
    ('{"error": "NotFound"}', "error", {"error.type": "NotFound"}, "notfound"),
    ("x", "error", {"error.type": "TimeoutException"}, "timeout"),
    ("x", "error", {"error.type": "RateLimited"}, "ratelimit"),
    ("x", "error", {"error.type": "NotFound"}, "notfound"),
    ("x", "error", {"error.type": "ValidationError"}, "invalid"),
    ("x", "error", {"error.type": "KeyError"}, "error"),
    ('{"status": 429}', "ok", {}, "ratelimit"),
])
def test_classify_tool(result, status, extra, expected):
    attrs = {"gen_ai.tool.name": "t", "gen_ai.tool.call.result": result, **extra}
    assert classify_tool(attrs, status) == expected


def test_custom_classifier_overrides():
    attrs = {"gen_ai.tool.name": "price", "gen_ai.tool.call.result": '{"price": 0}'}
    assert classify_tool(attrs, "ok", {"price": lambda t, r, a: "empty" if r["price"] == 0 else None}) == "empty"


def test_final_outcome():
    ans = json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": "v1.2"}]}])
    call = json.dumps([{"role": "assistant", "parts": [{"type": "tool_call", "name": "x"}]}])
    assert final_outcome({"gen_ai.output.messages": ans}, "ok") == "answer"
    assert final_outcome({"gen_ai.output.messages": call}, "ok") == "toolcall"
    assert final_outcome({"gen_ai.output.messages": "[]"}, "ok") == "silent"
    assert final_outcome({"gen_ai.response.finish_reasons": '["length"]'}, "ok") == "truncated"


# --------------------------------------------------------------- signature
def S(kind, name, outcome, t, args="", tok=0):
    return Step(kind=kind, name=name, outcome=outcome, start=t, end=t + 0.5, args_key=args,
                tokens_in=tok)


def test_rle_buckets_keep_cardinality_low():
    def sig(n):
        steps = [S("tool", "search", "empty", i, args=str(i)) for i in range(n)]
        return build_signature(steps + [S("chat", "m", "answer", 100)])
    assert sig(3) == sig(5) == "search:emptyx3-5 > =>answer"
    assert sig(7) == sig(40) == "search:emptyx6+ > =>answer"
    assert sig(2) != sig(3)


def test_cycle_folding_and_budget():
    steps = []
    for i in range(3):
        steps += [S("tool", "a", "ok", 2 * i), S("tool", "b", "empty", 2 * i + 1)]
    steps.append(S("chat", "m", "toolcall", 99))
    assert build_signature(steps) == "(a:ok|b:empty)x3-5 > =>budget"


def test_path_id_is_stable_and_agent_scoped():
    assert path_id("x", "a > =>answer") == path_id("x", "a > =>answer")
    assert path_id("x", "a > =>answer") != path_id("y", "a > =>answer")


# ------------------------------------------------------------------ motifs
def test_retry_loop_and_waste():
    steps = [S("chat", "m", "toolcall", 0, tok=100)]
    t = 1
    for i in range(4):
        steps.append(S("tool", "get", "notfound", t, args=f'{{"r":{i}}}')); t += 1
        steps.append(S("chat", "m", "toolcall" if i < 3 else "answer", t, tok=200)); t += 1
    sig = build_signature(steps)
    a = analyse(steps, sig)
    assert {"retry_loop", "arg_guessing", "dead_tool", "answered_without_data"} <= set(a.motifs)
    assert a.motifs[0] == "answered_without_data"  # most severe first
    assert a.verdict == "broken"
    assert a.wasted_tool_calls == 3 and a.tokens_wasted == 600


def test_same_args_retry():
    steps = [S("tool", "get", "error", 0, args="A"), S("tool", "get", "error", 2, args="A"),
             S("tool", "get", "ok", 4, args="B"), S("chat", "m", "answer", 6)]
    assert "same_args_retry" in analyse(steps, build_signature(steps)).motifs


def test_ungrounded_answer_needs_evidence_tool():
    steps = [S("tool", "search_repos", "ok", 0), S("tool", "get_readme", "ok", 1),
             S("chat", "m", "answer", 2)]
    sig = build_signature(steps)
    assert analyse(steps, sig).verdict == "healthy"
    a = analyse(steps, sig, evidence_tools={"get_latest_release"})
    assert a.motifs == ["ungrounded_answer"] and a.verdict == "broken"


def test_healthy_recovery_is_not_an_issue():
    steps = [S("tool", "get", "notfound", 0, args="A"), S("tool", "search", "ok", 1),
             S("tool", "get", "ok", 2, args="B"), S("chat", "m", "answer", 3)]
    assert analyse(steps, build_signature(steps)).verdict == "healthy"


# -------------------------------------------------------------------- hook
class Cap(Transport):
    items = []

    def capture_envelope(self, env):
        for it in env.items:
            Cap.items.append((it.type, it.payload.json))


@pytest.fixture
def sentry():
    Cap.items = []
    chained = []
    hook = Pathprint(evidence={"outer": {"lookup"}},
                     chain=lambda s, h: (chained.append(s.get("name")), s)[1])
    sentry_sdk.init(dsn="https://k@o0.ingest.sentry.io/0", transport=Cap,
                    traces_sample_rate=1.0, before_send_span=hook, release="t@1")
    yield hook, chained
    sentry_sdk.flush()
    sentry_sdk.init(dsn=None)


def _span(name, op, **attrs):
    return sentry_sdk.start_span(name=name, attributes={"sentry.op": op, **attrs})


def test_hook_end_to_end_with_subagent(sentry):
    hook, chained = sentry
    out = json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": "done"}]}])
    sentry_sdk.new_trace()
    sentry_sdk.ai.set_conversation_id("conv_1")
    with _span("invoke_agent outer", "gen_ai.invoke_agent", **{"gen_ai.agent.name": "outer"}):
        with _span("chat m", "gen_ai.chat", **{"gen_ai.usage.input_tokens": 10}):
            pass
        with _span("invoke_agent inner", "gen_ai.invoke_agent", **{"gen_ai.agent.name": "inner"}):
            for _ in range(3):
                with _span("execute_tool lookup", "gen_ai.execute_tool", **{
                        "gen_ai.tool.name": "lookup",
                        "gen_ai.tool.call.result": '{"message":"Not Found"}'}):
                    pass
            with _span("chat m", "gen_ai.chat", **{"gen_ai.output.messages": out}):
                pass
        with _span("chat m", "gen_ai.chat", **{"gen_ai.output.messages": out}):
            pass
    sentry_sdk.flush()

    inner, outer = hook.runs[-2], hook.runs[-1]
    assert inner["agent"] == "inner" and inner["signature"] == "lookup:notfoundx3-5 > =>answer"
    assert inner["verdict"] == "broken" and inner["sentry_tool_errors"] == 0
    assert outer["signature"] == "agent[inner]:error > =>answer"
    assert outer["motifs"][0] == "answered_without_data"
    assert outer["conversation_id"] == "conv_1"
    assert "invoke_agent outer" in chained  # user's own hook still runs

    events = [p for t, p in Cap.items if t == "event"]
    assert len(events) == 2
    ev = next(e for e in events if e["tags"]["gen_ai.agent.name"] == "inner")
    assert ev["fingerprint"] == ["pathprint", "inner", inner["id"]]
    assert ev["contexts"]["trace"]["span_id"] == inner["span_id"]
    assert ev["release"] == "t@1" and ev["level"] == "error"

    spans = [i for t, p in Cap.items if t == "span" for i in p["items"]]
    tool = next(s for s in spans if s["name"] == "execute_tool lookup")
    assert tool["status"] == "ok" and tool["attributes"]["pathprint.outcome"]["value"] == "notfound"
    agent = next(s for s in spans if s["name"] == "invoke_agent inner")
    assert agent["attributes"]["pathprint.hidden_tool_failures"]["value"] == 3


def test_hook_never_raises_on_garbage(sentry):
    hook, _ = sentry
    span = {"attributes": {"sentry.op": "gen_ai.execute_tool", "gen_ai.tool.call.result": object()}}
    assert hook(span, {}) is span


# -------------------------------------------------------------------- diff
def test_diff_reports_both_views():
    def run(rel, pid, sig, verdict, tok, failed=0, errs=0):
        return {"release": rel, "id": pid, "signature": sig, "verdict": verdict,
                "tokens_total": tok, "tokens_wasted": 0, "failed_tool_calls": failed,
                "sentry_tool_errors": errs, "duration_s": 1.0}
    runs = [run("a", "p1", "x > =>answer", "healthy", 1000)] * 8 + \
           [run("b", "p2", "readme > =>answer", "broken", 600)] * 6 + \
           [run("b", "p1", "x > =>answer", "healthy", 1000)] * 2
    out = diff(runs, "a", "b")
    assert "(-30%)" in out and "+75.0 pts" in out and "NEW" in out


# ------------------------------------------------- real client, mocked wire
def test_openai_compatible_client_drives_the_agent(sentry, monkeypatch):
    import httpx
    from repo_scout import agent, offline
    from repo_scout.llm import OpenAICompatible
    from repo_scout.tools import GitHub, make_tools

    hook, _ = sentry
    hook.evidence = {"repo-scout": {"get_latest_release"}}
    turns = iter([
        {"tool_calls": [{"id": "c1", "type": "function", "function": {
            "name": "search_repos", "arguments": '{"query": "vllm"}'}}]},
        {"tool_calls": [{"id": "c2", "type": "function", "function": {
            "name": "get_latest_release", "arguments": '{"owner":"vllm-project","repo":"vllm"}'}}]},
        {"content": "v0.0.0-demo"},
    ])

    def handler(req):
        body = json.loads(req.content)
        assert body["tools"] and body["messages"][0]["role"] == "system"
        msg = {"role": "assistant", "content": None, **next(turns)}
        return httpx.Response(200, json={"id": "r1", "model": "open-weight-x", "choices": [
            {"message": msg, "finish_reason": "tool_calls" if "tool_calls" in msg else "stop"}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 7}})

    monkeypatch.setenv("LLM_BASE_URL", "http://llm.local/v1")
    monkeypatch.setenv("LLM_MODEL", "open-weight-x")
    llm = OpenAICompatible(transport=httpx.MockTransport(handler))
    tools = make_tools(GitHub(transport=offline.transport()), "v3")
    assert agent.run("Newest vLLM release?", llm, tools, "v3", "conv_x") == "v0.0.0-demo"
    r = hook.runs[-1]
    assert r["signature"] == "search_repos:ok > get_latest_release:ok > =>answer"
    assert r["verdict"] == "healthy" and r["tokens_total"] == 171
