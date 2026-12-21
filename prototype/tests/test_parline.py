import json
import random

import httpx
import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from parline import Parline, ParBook, PriceFeed, Resolver
from parline.feed import Quote, Venue
from parline.ledger import COMPONENTS, build
from parline.par import Par
from parline.statement import boot_diff, render
from pathprint.signature import Step

FEED = PriceFeed()  # bundled real snapshot (OpenRouter, recorded 2026-12-20)


# --------------------------------------------------------------- resolver
@pytest.mark.parametrize("raw,expected", [
    ("qwen3.8:27b", "qwen/qwen3.8-27b"),                         # Ollama
    ("Qwen/Qwen3.8-27B", "qwen/qwen3.8-27b"),                    # Hugging Face
    ("accounts/fireworks/models/qwen3p8-27b", "qwen/qwen3.8-27b"),  # Fireworks
    ("qwen3.8-27b-instruct-q4_k_m.gguf", "qwen/qwen3.8-27b"),    # llama.cpp
    ("gpt-oss:20b", "openai/gpt-oss-20b"),
    ("llama3.3:70b-instruct-q4_K_M", "meta-llama/llama-3.3-70b-instruct"),
    ("openai/gpt-oss-120b", "openai/gpt-oss-120b"),
])
def test_resolver_maps_local_names(raw, expected):
    assert Resolver(FEED.catalog).resolve(raw).model_id == expected


@pytest.mark.parametrize("raw", ["qwen3:4b", "qwen3.8:4b", "my-finetune", "", None])
def test_resolver_refuses_wrong_sizes_and_unknowns(raw):
    assert Resolver(FEED.catalog).resolve(raw) is None


def test_alias_wins():
    r = Resolver(FEED.catalog, aliases={"house-model": "openai/gpt-oss-20b"})
    assert r.resolve("house-model").method == "alias"


# ------------------------------------------------------------------- feed
def test_quote_from_real_snapshot_has_a_spread():
    q = FEED.quote("qwen/qwen3.8-27b")
    assert len(q.priced) >= 10
    best = q.best(5000, 300)
    assert best.cost(5000, 300) < q.mid_cost(5000, 300)
    assert all(v.cost(5000, 300) >= best.cost(5000, 300) for v in q.priced)


def test_free_tiers_are_not_the_market():
    q = Quote("m", "t", [Venue("free", 0, 0), Venue("a", 1e-6, 2e-6), Venue("b", 3e-6, 4e-6)])
    assert q.best(100, 10).provider == "a" and len(q.priced) == 2


def test_live_feed_parses_endpoints_and_falls_back_to_catalog():
    def handler(req):
        if req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [
                {"id": "x/m-7b", "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
                {"id": "x/n-7b", "pricing": {"prompt": "0.000003", "completion": "0.000004"}}]})
        if req.url.path.endswith("/x/m-7b/endpoints"):
            return httpx.Response(200, json={"data": {"endpoints": [
                {"provider_name": "A", "pricing": {"prompt": "0.0000005", "completion": "0.000001"}},
                {"provider_name": "B", "pricing": {"prompt": "-1", "completion": "-1"}}]}})
        return httpx.Response(500)
    f = PriceFeed(snapshot=None, live=True, http=httpx.Client(transport=httpx.MockTransport(handler)))
    q = f.quote("x/m-7b")
    assert [v.provider for v in q.venues] == ["A"]          # -1 "variable" price dropped
    assert f.quote("x/n-7b").venues[0].provider == "catalog"  # endpoints failed: headline price


# ------------------------------------------------------------------- par
def test_par_is_robust_and_provisional_until_enough_runs(tmp_path):
    pb = ParBook(path=str(tmp_path / "par.json"), min_runs=5)
    for c in (1.0, 1.1, 0.9, 1.0):
        pb.add_clean("a", "t", c, 3, 2.0)
    assert pb.par("a", "t").provisional
    pb.add_clean("a", "t", 50.0, 9, 30.0)          # one runaway run
    p = pb.par("a", "t")
    assert not p.provisional and p.cost == 1.0 and p.lo <= p.cost <= p.hi
    assert ParBook(path=str(tmp_path / "par.json")).par("a", "t").n == 5   # persisted


def test_pinned_par():
    p = ParBook(pinned={"a/t": {"cost": 0.002, "calls": 2}}).par("a", "t")
    assert p.pinned and p.cost == 0.002 and p.per_call == 0.001


# ----------------------------------------------------------------- ledger
def chat(t, mid, paid=None, sid=None):
    s = Step("chat", "m", "toolcall", t, t + 0.4, span_id=sid or f"c{t}")
    s.attrs.update(mid=mid, paid=paid)
    return s


def tool(t, name, outcome):
    return Step("tool", name, outcome, t, t + 0.4, span_id=f"t{t}")


def test_waste_detour_and_identity():
    par = Par(cost=0.30, lo=0.3, hi=0.3, calls=3, duration_s=0, n=10, provisional=False)
    steps = [chat(0, 0.10), tool(1, "get", "notfound"), chat(2, 0.10, sid="waste1"),
             tool(3, "get", "notfound"), chat(4, 0.12, sid="waste2"),
             tool(5, "search", "ok"), chat(6, 0.10), tool(7, "get", "ok"), chat(8, 0.10)]
    L = build(steps, par, failed=False)
    # only the turn between two failed `get` calls is waste; the turn after the
    # second failure switched to `search`, which is a productive decision
    assert L.components["waste"] == pytest.approx(0.10) and L.waste_calls == 1
    assert L.components["detour"] == pytest.approx(0.10)    # 4 productive turns vs par's 3
    assert L.components["bloat"] == pytest.approx(0.02)     # the 0.12 turn is above par's 0.10
    assert L.over_par == pytest.approx(0.22)
    assert L.dominant == "waste" and L.top_span == "waste1"
    assert sum(L.components.values()) == pytest.approx(L.over_par)


def test_identity_holds_for_random_runs():
    rng = random.Random(3)
    for _ in range(300):
        par = Par(rng.uniform(.1, 1), 0, 0, rng.randint(1, 5), 1, 9, False)
        steps, t = [], 0
        for _ in range(rng.randint(1, 9)):
            paid = rng.uniform(0, .3) if rng.random() < .5 else None
            steps.append(chat(t, rng.uniform(0, .3), paid)); t += 1
            steps.append(tool(t, rng.choice("ab"), rng.choice(["ok", "notfound", "empty"]))); t += 1
        L = build(steps, par, failed=False)
        assert sum(L.components.values()) == pytest.approx(L.over_par)
        assert L.cost_paid == pytest.approx(L.par + L.over_par)


def test_failed_run_is_all_failure_cost():
    L = build([chat(0, .2), tool(1, "a", "notfound"), chat(2, .1)], None, failed=True)
    assert L.components["failure"] == pytest.approx(.3) and L.dominant == "failure"


def test_unpriced_calls_reduce_coverage():
    s = chat(0, None)
    L = build([s, chat(1, .1)], None, failed=False)
    assert L.priced_calls == 1 and L.coverage == .5


# ------------------------------------------------------------------ hook
class Cap(Transport):
    items = []

    def capture_envelope(self, env):
        for it in env.items:
            Cap.items.append((it.type, it.payload.json))


def _attrs(s):
    return {k: v["value"] for k, v in s["attributes"].items()}


@pytest.fixture
def parline(tmp_path):
    Cap.items = []
    hook = Parline(feed=FEED, parbook=ParBook(path=str(tmp_path / "par.json"), min_runs=3),
                   evidence={"scout": {"lookup"}})
    sentry_sdk.init(dsn="https://k@o0.ingest.sentry.io/0", transport=Cap,
                    traces_sample_rate=1.0, before_send_span=hook, release="scout@1")
    yield hook
    sentry_sdk.flush()
    sentry_sdk.init(dsn=None)


ANSWER = json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": "v1.2"}]}])
CALL = json.dumps([{"role": "assistant", "parts": [{"type": "tool_call", "name": "lookup"}]}])


def _run(model, provider, tool_results, tokens=(4000, 200)):
    sentry_sdk.new_trace()
    with sentry_sdk.start_span(name="invoke_agent scout", attributes={
            "sentry.op": "gen_ai.invoke_agent", "gen_ai.agent.name": "scout",
            "parline.task": "lookup_task"}):
        for res in tool_results:
            with sentry_sdk.start_span(name="chat", attributes={
                    "sentry.op": "gen_ai.chat", "gen_ai.request.model": model,
                    "gen_ai.provider.name": provider, "gen_ai.output.messages": CALL,
                    "gen_ai.usage.input_tokens": tokens[0], "gen_ai.usage.output_tokens": tokens[1]}):
                pass
            with sentry_sdk.start_span(name="execute_tool lookup", attributes={
                    "sentry.op": "gen_ai.execute_tool", "gen_ai.tool.name": "lookup",
                    "gen_ai.tool.call.result": res}):
                pass
        with sentry_sdk.start_span(name="chat", attributes={
                "sentry.op": "gen_ai.chat", "gen_ai.request.model": model,
                "gen_ai.provider.name": provider, "gen_ai.output.messages": ANSWER,
                "gen_ai.usage.input_tokens": tokens[0], "gen_ai.usage.output_tokens": tokens[1]}):
            pass


def test_local_model_gets_market_cost_and_par(parline):
    ok = '{"tag": "v1.2"}'
    for _ in range(4):
        _run("qwen3.8:27b", "ollama", [ok])
    sentry_sdk.flush()
    spans = [i for t, p in Cap.items if t == "span" for i in p["items"]]
    chat_span = _attrs(next(s for s in spans if s["name"] == "chat"))
    assert chat_span["parline.model_id"] == "qwen/qwen3.8-27b"
    assert chat_span["parline.cost.basis"] == "market_mid_equivalent"
    assert chat_span["gen_ai.cost.total_tokens"] == pytest.approx(chat_span["parline.cost.mid"])
    assert chat_span["parline.cost.best"] < chat_span["parline.cost.mid"]
    agent = _attrs([s for s in spans if s["name"] == "invoke_agent scout"][-1])
    assert agent["parline.verdict"] == "on_par" and agent["parline.par.n"] == 3
    assert parline.runs[-1]["ratio"] == pytest.approx(1.0)


def test_exactly_named_hosted_model_is_left_to_sentry(parline):
    _run("openai/gpt-oss-20b", "openrouter", ['{"tag": "v1"}'])
    sentry_sdk.flush()
    spans = [i for t, p in Cap.items if t == "span" for i in p["items"]]
    chat_span = _attrs(next(s for s in spans if s["name"] == "chat"))
    assert "gen_ai.cost.total_tokens" not in chat_span   # Sentry can price this itself
    assert chat_span["parline.priced"] is True


def test_blind_spend_and_over_par_issues(parline):
    ok, nf = '{"tag": "v1.2"}', '{"message": "Not Found"}'
    for _ in range(3):
        _run("qwen3.8:27b", "ollama", [ok])                 # learn par
    _run("qwen3.8:27b", "ollama", [nf, nf])                 # failed: blind spend
    _run("qwen3.8:27b", "ollama", [nf, nf, nf, ok])         # recovers, far over par
    sentry_sdk.flush()
    events = [p for t, p in Cap.items if t == "event" and p.get("logger") == "parline"]
    blind = next(e for e in events if e["tags"]["parline.verdict"] == "blind")
    assert blind["fingerprint"] == ["parline", "scout", "lookup_task", "failure"]
    assert "bought nothing" in blind["message"]
    over = next(e for e in events if e["tags"]["parline.verdict"] == "far_over_par")
    assert over["tags"]["parline.dominant"] == "waste"
    # the issue opens on the span that carries most of the excess
    top = parline.runs[-1]["top_span"]
    assert top and over["contexts"]["trace"]["span_id"] == top
    spans = {i["span_id"]: i for t, p in Cap.items if t == "span" for i in p["items"]}
    assert spans[top]["name"] == "chat"                     # a model turn, not the agent
    assert parline.parbook.par("scout", "lookup_task").n == 3   # bad runs never move par


def test_unknown_model_is_marked_unpriced(parline):
    _run("my-private-finetune", "local", ['{"tag": "v1"}'])
    sentry_sdk.flush()
    assert parline.runs[-1]["parline_verdict"] == "unpriced"


# -------------------------------------------------------------- statement
def test_statement_diff_is_significant_only_when_it_should_be():
    def r(rel, cost, verdict="on_par"):
        return {"release": rel, "task": "t", "cost_mid": cost, "parline_verdict": verdict,
                "over_par": 0.0, "components": {c: 0.0 for c in COMPONENTS}, "ratio": 1.0}
    rng = random.Random(1)
    a = [r("a", rng.gauss(1.0, .05)) for _ in range(30)]
    b = [r("b", rng.gauss(0.6, .05)) for _ in range(30)]
    est, lo, hi = boot_diff(a, b)
    assert est == pytest.approx(-0.4, abs=.05) and hi < 0
    c = [r("c", rng.gauss(1.0, .05)) for _ in range(30)]
    _, lo2, hi2 = boot_diff(a, c)
    assert lo2 < 0 < hi2
    assert "significant" in render(a + b, "a", "b")


def test_live_fetch_inside_hook_neither_deadlocks_nor_leaks_spans(tmp_path):
    """Regression: a live price fetch inside before_send_span used to create an
    httpx span, re-enter the hook while it held its lock, and hang forever."""
    def handler(req):
        return httpx.Response(200, json={"data": {"endpoints": [
            {"provider_name": "A", "pricing": {"prompt": "0.0000001", "completion": "0.000001"}}]}})
    Cap.items = []
    feed = PriceFeed(live=True, http=httpx.Client(transport=httpx.MockTransport(handler)))
    hook = Parline(feed=feed, parbook=ParBook(path=str(tmp_path / "p.json")))
    sentry_sdk.init(dsn="https://k@o0.ingest.sentry.io/0", transport=Cap,
                    traces_sample_rate=1.0, before_send_span=hook)
    try:
        _run("qwen3.8:27b", "ollama", ['{"tag": "v1"}'])
        sentry_sdk.flush()
        names = [i["name"] for t, p in Cap.items if t == "span" for i in p["items"]]
        assert not any("openrouter" in n for n in names)
        assert hook.runs[-1]["cost_mid"] is not None
    finally:
        sentry_sdk.init(dsn=None)


# ------------------------------------------------------- spend regression
from parline.regression import RegressionWatch
from parline.statement import hosts


def _feed(w, release, n, cost, ok_rate, rng, comps=None):
    out = None
    for _ in range(n):
        ok = rng.random() < ok_rate
        c = {k: 0.0 for k in COMPONENTS}
        if not ok:
            c["failure"] = cost
        c.update(comps or {})
        out = w.observe("a", "t", release, rng.gauss(cost, cost * .05), ok, c) or out
    return out


def test_regression_fires_when_failures_make_success_dearer(tmp_path):
    rng = random.Random(4)
    w = RegressionWatch(path=str(tmp_path / "r.json"), min_runs=12, check_every=4)
    assert _feed(w, "v1", 24, 1.0, .95, rng) is None          # first release: baseline only
    reg = _feed(w, "v2", 24, 0.8, .45, rng)                   # cheaper per run, fails more
    assert reg and reg.release == "v2" and reg.baseline == "v1"
    assert reg.lo > .15 and reg.driver == "failure"
    assert _feed(w, "v2", 8, 0.8, .45, rng) is None           # reported once per release
    assert RegressionWatch(path=str(tmp_path / "r.json")).reported   # persisted


def test_no_regression_on_noise_or_improvement():
    rng = random.Random(5)
    w = RegressionWatch(min_runs=12)
    _feed(w, "v1", 30, 1.0, .9, rng)
    assert _feed(w, "v2", 30, 1.0, .9, rng) is None           # same distribution
    assert _feed(w, "v3", 30, 0.6, .95, rng) is None          # better


def test_regression_issue_and_conversation_totals_reach_sentry(parline):
    parline.regressions = RegressionWatch(min_runs=4, check_every=2)
    ok, nf = '{"tag": "v1.2"}', '{"message": "Not Found"}'
    sentry_sdk.init(dsn="https://k@o0.ingest.sentry.io/0", transport=Cap, traces_sample_rate=1.0,
                    before_send_span=parline, release="scout@1")
    for _ in range(6):
        _run("qwen3.8:27b", "ollama", [ok])
    sentry_sdk.init(dsn="https://k@o0.ingest.sentry.io/0", transport=Cap, traces_sample_rate=1.0,
                    before_send_span=parline, release="scout@2")
    for i in range(6):
        sentry_sdk.ai.set_conversation_id("conv-z")
        _run("qwen3.8:27b", "ollama", [nf, nf] if i % 2 else [nf, nf, ok])
    sentry_sdk.flush()
    regs = [p for t, p in Cap.items if t == "event"
            and p.get("tags", {}).get("parline.kind") == "spend_regression"]
    assert len(regs) == 1
    assert regs[0]["fingerprint"] == ["parline-regression", "scout", "lookup_task", "scout@2"]
    assert parline.runs[-1]["conversation_spend"] > parline.runs[-2]["conversation_spend"]


def test_host_scorecard_ranks_by_cost_per_success():
    def r(host, cost, ok):
        return {"host": host, "cost_mid": cost, "parline_verdict": "on_par" if ok else "blind",
                "components": {c: (0.0 if ok else cost) if c == "failure" else 0.0 for c in COMPONENTS}}
    runs = [r("cheap-fp4", .5, i % 2 == 0) for i in range(10)] + [r("solid-fp8", .8, True) for _ in range(10)]
    table = hosts(runs)
    assert table.index("solid-fp8") < table.index("cheap-fp4")   # cheaper per token, dearer per success
