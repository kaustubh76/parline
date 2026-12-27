"""The hook against a real ``sentry_sdk`` with an in-memory transport.

Two layers:
* direct: call the hook with span dicts in SDK delivery order (fast, exact).
* sdk: emit real spans through sentry_sdk and read the envelopes back. These
  prove the assumptions of spec section 11 on the SDK version actually installed.
"""

import threading

import pytest
import sentry_sdk

from parline import Parline
from tests.conftest import agent_span, chat_span, run_spans, tool_span

pytestmark = pytest.mark.integration
NOT_FOUND = {"message": "Not Found", "documentation_url": "https://docs.github.com/rest", "status": "404"}


def deliver(hook, spans):
    return [hook(s, {}) for s in spans]


def clean_run(agent="repo-scout", **akw):
    return run_spans([chat_span(tool_call="search_repos", text=None),
                      tool_span("search_repos", {"q": "vllm"}, {"items": [{"full_name": "vllm-project/vllm"}]}),
                      chat_span(tool_call="get_latest_release", text=None),
                      tool_span("get_latest_release", {"owner": "vllm-project", "repo": "vllm"},
                                {"tag_name": "v0.13.0"}, http=200),
                      chat_span(text="v0.13.0")], agent_span(agent, **akw))


def guessing_run():
    return run_spans([chat_span(tool_call="get_latest_release", text=None),
                      tool_span("get_latest_release", {"owner": "vllm", "repo": "vllm"}, NOT_FOUND),
                      chat_span(tool_call="get_latest_release", text=None),
                      tool_span("get_latest_release", {"owner": "vllm-ai", "repo": "vllm"}, NOT_FOUND),
                      chat_span(text="The latest vLLM release is v0.6.0.")], agent_span())


# ------------------------------------------------------------- direct layer
def test_tool_span_gets_outcome_even_when_status_ok(cfg):
    hook = Parline(cfg)
    out = deliver(hook, guessing_run())
    assert out[1]["attributes"]["parline.outcome"] == "notfound"
    assert out[1]["attributes"]["parline.failed"] is True
    assert out[1]["status"] == "ok"                    # Parline never rewrites Sentry's status


def test_agent_span_carries_path_and_money(cfg):
    hook = Parline(cfg)
    agent = deliver(hook, guessing_run())[-1]["attributes"]
    assert agent["parline.path.verdict"] == "broken"
    assert agent["parline.path.motifs"].startswith("answered_without_data")
    assert agent["parline.hidden_tool_failures"] == 2
    assert agent["parline.verdict"] == "blind"
    assert agent["parline.cost.mid"] > 0 and agent["parline.c.failure"] == agent["parline.cost.actual"]


def test_model_spans_are_marked_from_snapshot(cfg):
    hook = Parline(cfg)
    chat = deliver(hook, clean_run())[0]["attributes"]
    assert chat["parline.priced"] is True and chat["parline.model_id"] == "qwen/qwen3.8-27b"
    assert chat["parline.hosts"] >= 10 and chat["parline.cost.best"] <= chat["parline.cost.mid"]
    assert chat["parline.mark.asof"] == "2026-12-20T11:06:43Z"


def test_write_cost_billed_only(cfg):
    from dataclasses import replace
    hook = Parline(replace(cfg, write_cost="billed_only"))
    spans = run_spans([chat_span(billed=0.00042, served_by="DeepInfra"), chat_span()], agent_span())
    out = deliver(hook, spans)
    assert out[0]["attributes"]["gen_ai.cost.total_tokens"] == pytest.approx(0.00042)
    assert out[0]["attributes"]["parline.cost.basis"] == "billed"
    assert "gen_ai.cost.total_tokens" not in out[1]["attributes"]


def test_a_free_model_run_costs_its_market_price(cfg):
    """OpenRouter's free endpoints bill $0 (usage.cost 0). The run is judged at the market of
    the paid model of the same name, so par, ratio and issues mean what they do on a paid
    model; the $0 the app reported stays on the span."""
    hook = Parline(cfg)
    free = "qwen/qwen3.8-27b:free"
    out = deliver(hook, run_spans([chat_span(free, billed=0.0, served_by="Nvidia"),
                                   chat_span(free, billed=0.0)], agent_span()))
    chat, agent = out[0]["attributes"], out[-1]["attributes"]
    assert chat["parline.model_id"] == "qwen/qwen3.8-27b" and chat["parline.billed_usd"] == 0.0
    assert "parline.cost.paid" not in chat and chat["parline.cost.mid"] > 0
    assert agent["parline.cost.mid"] > 0
    assert agent["parline.cost.actual"] == pytest.approx(agent["parline.cost.mid"])


def test_write_cost_never(cfg):
    from dataclasses import replace
    hook = Parline(replace(cfg, write_cost="never"))
    out = deliver(hook, run_spans([chat_span(billed=0.00042)], agent_span()))
    assert "gen_ai.cost.total_tokens" not in out[0]["attributes"]


def test_par_learns_then_judges(cfg):
    hook = Parline(cfg)
    for _ in range(5):
        a = deliver(hook, clean_run())[-1]["attributes"]
    assert a["parline.par.n"] == 4 and a["parline.par.provisional"] is True  # judged before recorded
    a = deliver(hook, clean_run())[-1]["attributes"]
    assert a["parline.par.provisional"] is False and a["parline.verdict"] == "on_par"


def test_non_genai_spans_pass_through_untouched(cfg):
    hook = Parline(cfg)
    s = {"trace_id": "f" * 32, "span_id": "1" * 16, "name": "db.query", "status": "ok",
         "start_timestamp": 0, "end_timestamp": 1, "attributes": {"sentry.op": "db"}}
    assert hook(dict(s), {}) == s


def test_never_raises_on_malformed_spans(cfg):
    hook = Parline(cfg)
    for bad in ({}, {"attributes": None}, {"attributes": {"sentry.op": "gen_ai.chat"}},
                {"attributes": {"sentry.op": "gen_ai.invoke_agent"}, "trace_id": None},
                {"attributes": {"sentry.op": "gen_ai.execute_tool", "gen_ai.tool.call.result": "\x00"}}):
        assert hook(bad, {}) is bad                    # unchanged object back, no exception


def test_memory_is_bounded(cfg):
    from dataclasses import replace
    hook = Parline(replace(cfg, max_traces=50))
    for i in range(500):                                # orphan children, agent span never arrives
        hook(tool_span("x", {}, {}, trace_id=f"{i:032x}"), {})
    assert len(hook._buffers) <= 50                    # documented test seam


def test_issues_have_trace_context_and_fingerprints(cfg, sentry_capture):
    transport, init = sentry_capture
    hook = Parline(cfg)
    init(hook)
    deliver(hook, guessing_run())
    sentry_sdk.flush()
    ev = [e for e in transport.events() if e.get("logger") == "parline"]
    assert len(ev) == 1
    assert ev[0]["fingerprint"][:3] == ["parline", "repo-scout", "release_lookup"]
    assert ev[0]["contexts"]["trace"]["trace_id"] == "a" * 32
    assert ev[0]["level"] == "error"                   # blind spend


def test_threads_do_not_cross_traces(cfg):
    hook = Parline(cfg)
    results = {}

    def worker(k):
        spans = clean_run()
        tid = f"{k:032x}"
        for s in spans:
            s["trace_id"] = tid
        results[k] = deliver(hook, spans)[-1]["attributes"]["parline.tool_calls"]

    ts = [threading.Thread(target=worker, args=(k,)) for k in range(16)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert set(results.values()) == {2}


# ------------------------------------------------------------------ sdk layer
def _attrs(op, d):
    out = {k: v for k, v in d.items() if k != "sentry.op"}
    out["sentry.op"] = op
    return out


def _emit_run(failing=False):
    """SDK 3.x style: ``start_span(name=, attributes={"sentry.op": ...})``; one trace per run."""
    sentry_sdk.new_trace()
    with sentry_sdk.start_span(name="invoke_agent repo-scout", attributes={
            "sentry.op": "gen_ai.invoke_agent", "gen_ai.agent.name": "repo-scout",
            "parline.task": "release_lookup"}):
        with sentry_sdk.start_span(name="chat qwen", attributes=_attrs(
                "gen_ai.chat", chat_span(tool_call="get_latest_release", text=None)["attributes"])):
            pass
        with sentry_sdk.start_span(name="execute_tool get_latest_release", attributes={
                "sentry.op": "gen_ai.execute_tool", "gen_ai.tool.name": "get_latest_release",
                "gen_ai.tool.call.result": '{"message": "Not Found"}' if failing else '{"tag_name": "v1"}'}):
            pass
        with sentry_sdk.start_span(name="chat qwen", attributes=_attrs(
                "gen_ai.chat", chat_span()["attributes"])):
            pass


def _value(v):
    return v.get("value") if isinstance(v, dict) else v


def test_sdk_delivers_children_first_and_keeps_edits(cfg, sentry_capture):
    """Spec 11, checks 1–2: ordering and that attribute edits survive to the envelope."""
    transport, init = sentry_capture
    hook = Parline(cfg)
    init(hook)
    _emit_run()
    sentry_sdk.flush()
    spans = transport.spans()
    agent = [s for s in spans if _value(s["attributes"].get("sentry.op")) == "gen_ai.invoke_agent"]
    assert agent, "agent span missing from envelope"
    assert _value(agent[0]["attributes"]["parline.path.verdict"]) == "healthy"
    tool = [s for s in spans if _value(s["attributes"].get("sentry.op")) == "gen_ai.execute_tool"]
    assert _value(tool[0]["attributes"]["parline.outcome"]) == "ok"


def test_issue_capture_inside_hook_does_not_recurse(cfg, sentry_capture):
    """Spec 4.4: capture_event from inside before_send_span must not deadlock or loop."""
    transport, init = sentry_capture
    hook = Parline(cfg)
    init(hook)
    done = threading.Event()

    def go():
        _emit_run(failing=True)
        sentry_sdk.flush()
        done.set()

    threading.Thread(target=go, daemon=True).start()
    assert done.wait(10), "deadlock: hook re-entered itself"


def test_agent_span_is_still_annotated_when_state_cannot_be_saved(cfg, monkeypatch):
    """Review finding: with an unwritable state folder the par/regression save raised out of
    the agent handler, so the span went out with no parline.* attributes and no run record."""
    import parline.store as store

    def unwritable(path, data):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(store, "save_json", unwritable)
    hook = Parline(cfg)
    spans = clean_run()
    spans[-1]["attributes"]["sentry.release"] = "repo-scout@v1"   # so the watch saves too
    agent = deliver(hook, spans)[-1]["attributes"]
    assert agent["parline.verdict"] == "no_par_yet"
    assert len(hook.runs) == 1
