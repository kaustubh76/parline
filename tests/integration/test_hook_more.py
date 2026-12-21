"""Hook behaviour the spec requires (sections 4.4, 5.4, 6.7, 7, 12) beyond the skeleton tests."""

import json
from dataclasses import replace

import httpx
import pytest
import sentry_sdk

import parline.pricing.feed as feed_mod
from parline import Parline
from tests.conftest import agent_span, chat_span, run_spans, span, tool_span

pytestmark = pytest.mark.integration
NOT_FOUND = {"message": "Not Found", "documentation_url": "https://docs.github.com/rest", "status": "404"}


def deliver(hook, spans):
    return [hook(s, {}) for s in spans]


def clean_run(**akw):
    return run_spans([chat_span(tool_call="search_repos", text=None),
                      tool_span("search_repos", {"q": "vllm"}, {"items": [{"full_name": "vllm-project/vllm"}]}),
                      chat_span(tool_call="get_latest_release", text=None),
                      tool_span("get_latest_release", {"owner": "vllm-project", "repo": "vllm"},
                                {"tag_name": "v0.13.0"}, http=200),
                      chat_span(text="v0.13.0")], agent_span(**akw))


def broken_run(**akw):
    return run_spans([chat_span(tool_call="get_latest_release", text=None),
                      tool_span("get_latest_release", {"owner": "vllm", "repo": "vllm"}, NOT_FOUND),
                      chat_span(text="Probably v0.6.0.")], agent_span(**akw))


def events(transport):
    return [e for e in transport.events() if e.get("logger") == "parline"]


# ------------------------------------------------------------------ par learning
def test_broken_runs_never_teach_par(cfg):
    hook = Parline(cfg)
    for _ in range(6):
        a = deliver(hook, broken_run())[-1]["attributes"]
    assert a["parline.verdict"] == "blind" and "parline.par" not in a
    a = deliver(hook, clean_run())[-1]["attributes"]
    assert a["parline.verdict"] == "no_par_yet"            # first clean run: nothing to judge by


def test_par_survives_a_restart(cfg):
    hook = Parline(cfg)
    for _ in range(5):
        deliver(hook, clean_run())
    a = deliver(Parline(cfg), clean_run())[-1]["attributes"]
    assert a["parline.par.n"] == 5 and a["parline.par.provisional"] is False


# ------------------------------------------------------------------ issues
def test_over_par_issue_opens_on_the_costly_span(cfg, sentry_capture):
    transport, init = sentry_capture
    pinned = replace(cfg.par, pinned={"repo-scout/release_lookup": {"cost": 0.0001, "calls": 3}})
    hook = Parline(replace(cfg, par=pinned))
    init(hook)
    spans = deliver(hook, clean_run())
    sentry_sdk.flush()
    agent = spans[-1]["attributes"]
    assert agent["parline.verdict"] == "far_over_par" and agent["parline.ratio"] >= 2
    (ev,) = events(transport)
    assert ev["level"] == "warning" and ev["fingerprint"][-1] == agent["parline.dominant"]
    assert ev["contexts"]["trace"]["span_id"] == agent["parline.top_span"]
    assert ev["contexts"]["trace"]["span_id"] in {s["span_id"] for s in spans[:-1]}
    assert " par: $" in ev["message"]


def test_provisional_par_never_raises_issues(cfg, sentry_capture):
    transport, init = sentry_capture
    hook = Parline(cfg)
    init(hook)
    for _ in range(3):
        deliver(hook, clean_run())
    deliver(hook, run_spans([chat_span(tin=40_000, tout=700, tool_call="x", text=None),
                             tool_span("x", {}, {"ok": 1}), chat_span(tin=40_000, text="done")],
                            agent_span()))
    sentry_sdk.flush()
    assert events(transport) == []


def test_path_issues_are_opt_in(cfg, sentry_capture):
    transport, init = sentry_capture
    hook = Parline(replace(cfg, path_issues=True, blind_spend_issues=False))
    init(hook)
    deliver(hook, broken_run())
    sentry_sdk.flush()
    (ev,) = events(transport)
    assert ev["fingerprint"][0] == "parline-path"


# --------------------------------------------------------------- cost writing
def test_market_mode_prices_unknown_names_only(cfg):
    hook = Parline(replace(cfg, write_cost="market"))
    local = chat_span(model="qwen3.8:27b", provider="ollama")
    exact = chat_span(model="qwen/qwen3.8-27b", provider="openrouter")
    preset = chat_span(model="qwen3.8:27b", provider="ollama")
    preset["attributes"]["gen_ai.cost.total_tokens"] = 0.5
    out = deliver(hook, run_spans([local, exact, preset], agent_span()))
    a = out[0]["attributes"]
    assert a["parline.cost.basis"] == "market_mid_equivalent"
    assert a["gen_ai.cost.total_tokens"] == pytest.approx(a["parline.cost.mid"])
    assert a["gen_ai.cost.input_tokens"] + a["gen_ai.cost.output_tokens"] == pytest.approx(
        a["gen_ai.cost.total_tokens"])
    assert "parline.cost.paid" not in a                     # local: nothing was paid
    assert "gen_ai.cost.total_tokens" not in out[1]["attributes"]   # Sentry prices exact ids
    assert out[2]["attributes"]["gen_ai.cost.total_tokens"] == 0.5  # never overwrite the app


def test_unresolvable_model_is_unpriced_not_zero(cfg):
    hook = Parline(cfg)
    out = deliver(hook, run_spans([chat_span(model="my-private-finetune", text="hi")], agent_span()))
    assert out[0]["attributes"]["parline.priced"] is False
    agent = out[-1]["attributes"]
    assert agent["parline.verdict"] == "unpriced" and "parline.cost.actual" not in agent


def test_written_values_are_never_none_or_non_finite(cfg):
    hook = Parline(cfg)
    for s in deliver(hook, clean_run()) + deliver(hook, broken_run()):
        for k, v in s["attributes"].items():
            if k.startswith("parline.") or k.startswith("gen_ai.cost."):
                assert v is not None and v == v and v not in (float("inf"), float("-inf")), k


# ------------------------------------------------------------ run log + state
def test_run_log_has_one_complete_line_per_run(cfg):
    hook = Parline(cfg)
    deliver(hook, clean_run())
    deliver(hook, broken_run(conversation="c-1"))
    rows = [json.loads(x) for x in open(cfg.local_log)]
    assert [r["verdict"] for r in rows] == ["no_par_yet", "blind"]
    assert rows[1]["conversation_id"] == "c-1" and rows[1]["components"]["failure"] > 0
    # no release attribute on these spans: falls back to the client (SDK auto-detects one)
    client = sentry_sdk.get_client()
    expected = client.options.get("release") if client.is_active() else None
    assert rows[0]["release"] == expected


def test_release_comes_from_the_span_first(cfg):
    hook = Parline(cfg)
    spans = clean_run()
    spans[-1]["attributes"]["sentry.release"] = "agent@9"
    deliver(hook, spans)
    assert hook.runs[-1].release == "agent@9"


def test_conversation_running_totals(cfg):
    hook = Parline(cfg)
    a1 = deliver(hook, clean_run(conversation="conv"))[-1]["attributes"]
    a2 = deliver(hook, broken_run(conversation="conv"))[-1]["attributes"]
    assert a2["parline.conversation.runs"] == 2
    assert a2["parline.conversation.spend"] == pytest.approx(
        a1["parline.cost.actual"] + a2["parline.cost.actual"])
    assert a2["parline.conversation.blind_spend"] == pytest.approx(a2["parline.cost.actual"])


# --------------------------------------------------------------- sub-agents
def test_sub_agent_is_one_step_of_its_parent(cfg):
    hook = Parline(cfg)
    outer = agent_span("lead", trace_id="b" * 32)
    inner = agent_span("researcher", trace_id="b" * 32, parent=outer["span_id"], start=1, end=4)
    kids = [chat_span(tool_call="search_repos", text=None, trace_id="b" * 32, parent=inner["span_id"], start=1, end=2),
            tool_span("search_repos", {"q": "x"}, {"items": [1]}, trace_id="b" * 32, parent=inner["span_id"], start=2, end=3),
            chat_span(text="found", trace_id="b" * 32, parent=inner["span_id"], start=3, end=3.5)]
    own = chat_span(text="summary", trace_id="b" * 32, parent=outer["span_id"], start=5, end=6)
    outer.update(start_timestamp=0.0, end_timestamp=7.0)
    out = deliver(hook, kids + [inner, own, outer])
    inner_a, outer_a = out[3]["attributes"], out[-1]["attributes"]
    assert inner_a["parline.path.signature"] == "search_repos:ok > =>answer"
    assert outer_a["parline.path.signature"] == "agent[researcher]:ok > =>answer"
    assert outer_a["parline.tool_calls"] == 0
    assert "b" * 32 not in hook._buffers                    # freed once the root agent closed


# ------------------------------------------------------------- failure safety
def test_internal_failure_leaves_the_span_exactly_as_it_arrived(cfg, monkeypatch, caplog):
    hook = Parline(cfg)
    monkeypatch.setattr(hook._par, "get", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    spans = clean_run()
    before = json.dumps(spans[-1], sort_keys=True)
    for _ in range(3):
        out = deliver(hook, [dict(s, attributes=dict(s["attributes"])) for s in spans])
    assert json.dumps(out[-1], sort_keys=True) == before
    assert sum("RuntimeError" in r.getMessage() for r in caplog.records) == 1   # logged once


def test_overrides_and_validation(cfg):
    hook = Parline(cfg, evidence={"repo-scout": ["get_latest_release"]}, write_cost="never")
    assert hook.config.write_cost == "never" and "get_latest_release" in hook.config.evidence["repo-scout"]
    assert Parline(cfg, evidence={"a": "get_latest_release"}).config.evidence["a"] == {
        "get_latest_release"}                                  # not {"g", "e", "t", ...}
    with pytest.raises(ValueError):
        Parline(cfg, write_cost="sometimes")
    with pytest.raises(TypeError):
        Parline(cfg, no_such_option=1)


def test_unrelated_traces_cost_nothing(cfg):
    hook = Parline(cfg)
    for i in range(100):
        hook(span("http.server", "GET /", trace_id=f"{i:032x}"), {})
    assert len(hook._buffers) == 0


# ------------------------------------------------- spec 4.4 #2: stray spans
def test_live_price_fetch_during_a_run_leaks_no_spans(cfg, sentry_capture):
    transport, init = sentry_capture
    calls = []

    def openrouter(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={"data": {"endpoints": [
            {"provider_name": "LiveHost", "pricing": {"prompt": "1e-7", "completion": "2e-7"}}]}})

    hook = Parline(replace(cfg, feed=replace(cfg.feed, live=True, cache_path=None)))
    hook._feed._transport = httpx.MockTransport(openrouter)   # documented test seam
    init(hook)
    sentry_sdk.new_trace()
    agent_attrs = {"sentry.op": "gen_ai.invoke_agent", "gen_ai.agent.name": "repo-scout"}
    with sentry_sdk.start_span(name="invoke_agent repo-scout", attributes=agent_attrs), \
            sentry_sdk.start_span(name="chat qwen", attributes=dict(chat_span()["attributes"])):
        pass
    feed_mod._executor().submit(lambda: None).result(timeout=10)   # let the background fetch finish
    sentry_sdk.flush()
    assert calls, "the run should have triggered a live fetch"
    names = [s["name"] for s in transport.spans()]
    assert not [n for n in names if "openrouter" in n.lower()], names
    assert len(names) == 2
