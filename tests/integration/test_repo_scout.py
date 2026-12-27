"""Repo Scout end to end through the real SDK and the Parline hook (offline: fake GitHub,
scripted model). Proves the agent's spans carry what Parline needs (spec 5.1)."""

import json

import pytest
import sentry_sdk
from sentry_sdk.transport import HttpTransport

from agents.repo_scout import run as run_mod
from agents.repo_scout.agent import RepoScout
from agents.repo_scout.grade import Grader
from agents.repo_scout.llm import Scripted
from agents.repo_scout.offline import github_transport, plan_for
from agents.repo_scout.prompts import EVIDENCE_TOOLS
from agents.repo_scout.questions import QUESTIONS
from agents.repo_scout.tools import GitHubTools
from parline import Parline

pytestmark = pytest.mark.integration


def _value(v):
    return v.get("value") if isinstance(v, dict) else v


def _attrs(s):
    return {k: _value(v) for k, v in s["attributes"].items()}


def run_one(release, qid, index, cfg, sentry_capture):
    transport, init = sentry_capture
    from dataclasses import replace
    hook = Parline(replace(cfg, evidence={"repo-scout": set(EVIDENCE_TOOLS)}))
    init(hook, release=f"repo-scout@{release}")
    q = next(x for x in QUESTIONS if x.qid == qid)
    tools = GitHubTools(release, transport=github_transport(), search_interval_s=0)
    agent = RepoScout(release, Scripted(plan_for(release, q, index)), tools,
                      conversation_id="conv-test", grader=Grader(tools.latest_tag, [q]))
    result = agent.run_many([q])[0]
    sentry_sdk.flush()
    spans = [_attrs(s) | {"_status": s.get("status"), "_name": s["name"]} for s in transport.spans()]
    return result, spans, hook


def test_v1_guessing_run_has_hidden_failures_and_waste(cfg, sentry_capture):
    result, spans, hook = run_one("v1", "rl-vllm", 0, cfg, sentry_capture)
    agent = next(s for s in spans if s["sentry.op"] == "gen_ai.invoke_agent")
    tools = [s for s in spans if s["sentry.op"] == "gen_ai.execute_tool"]
    chats = [s for s in spans if s["sentry.op"] == "gen_ai.chat"]
    assert result.correct is True and result.error is None
    assert agent["parline.path.signature"] == ("get_latest_release:notfoundx2 > search_repos:ok > "
                                               "get_latest_release:ok > =>answer")
    assert agent["parline.hidden_tool_failures"] == 2 and agent["parline.task"] == "release_lookup"
    assert agent["gen_ai.conversation.id"] == "conv-test"
    assert all(t["_status"] == "ok" for t in tools)                 # Sentry sees no failure...
    assert [t["parline.outcome"] for t in tools][:2] == ["notfound", "notfound"]   # ...Parline does
    assert all("http.response.status_code" in t for t in tools)
    assert all(c["parline.priced"] is True and c["parline.cost.mid"] > 0 for c in chats)
    assert hook.runs[-1].trace_id == result.trace_id


def test_v2_readme_answer_is_ungrounded_blind_spend(cfg, sentry_capture):
    transport, _ = sentry_capture
    result, spans, _ = run_one("v2", "rl-vllm", 0, cfg, sentry_capture)
    agent = next(s for s in spans if s["sentry.op"] == "gen_ai.invoke_agent")
    assert result.correct is False
    assert agent["parline.verdict"] == "blind" and "ungrounded_answer" in agent["parline.path.motifs"]
    issues = [e for e in transport.events() if e.get("logger") == "parline"]
    assert issues and issues[0]["contexts"]["trace"]["trace_id"] == result.trace_id


def test_budget_exhaustion_is_not_hidden_by_a_forced_answer(cfg, sentry_capture):
    result, spans, _ = run_one("v2", "rl-ruff", 11, cfg, sentry_capture)
    agent = next(s for s in spans if s["sentry.op"] == "gen_ai.invoke_agent")
    assert result.answer is None and result.steps == 8
    assert agent["parline.path.signature"].endswith("=>budget")
    assert "budget_exhausted" in agent["parline.path.motifs"]


def test_provider_crash_marks_the_run_and_is_kept(cfg, sentry_capture):
    transport, _ = sentry_capture
    result, spans, _ = run_one("v1", "rl-ruff", 11, cfg, sentry_capture)
    agent = next(s for s in spans if s["sentry.op"] == "gen_ai.invoke_agent")
    assert result.error and result.error.startswith("HTTP502") and result.trace_id
    assert agent["_status"] == "error" and agent["parline.verdict"] == "blind"
    assert any(e.get("exception") for e in transport.events())      # the crash itself is captured


# --------------------------------------------- no published release (Appendix C q6)
def run_plan(release, plan, cfg, sentry_capture, respond=None):
    """One run of a hand-written plan through the real hook with Repo Scout's classifiers.
    ``respond(request)`` may answer a request itself (return None to use the fake GitHub)."""
    from dataclasses import replace

    from agents.repo_scout.classifiers import CLASSIFIERS
    from agents.repo_scout.questions import Question
    transport, init = sentry_capture
    hook = Parline(replace(cfg, evidence={"repo-scout": set(EVIDENCE_TOOLS)},
                           classifiers=CLASSIFIERS))
    init(hook, release=f"repo-scout@{release}")
    q = Question("rl-hello", "release_lookup", "What is the latest release of Hello-World?",
                 "octocat/Hello-World")
    seen = []
    fake = github_transport()

    def handler(request):
        seen.append(request.url.path)
        own = respond(request) if respond else None
        return own if own is not None else fake.handle_request(request)

    import httpx
    tools = GitHubTools(release, transport=httpx.MockTransport(handler), search_interval_s=0)
    result = RepoScout(release, Scripted(plan), tools).run_many([q])[0]
    sentry_sdk.flush()
    spans = [_attrs(s) | {"_status": s.get("status")} for s in transport.spans()]
    return result, spans, seen


def hello_plan(owner="octocat", repo="Hello-World"):
    from agents.repo_scout.llm import ChatResult, tool_call

    def call(name, **kw):
        return ChatResult(None, [tool_call(name, kw, f"c_{name}")], "tool_calls", 900, 40,
                          "qwen/qwen3.8-27b")
    return [call("search_repos", query="Hello-World"),
            call("get_latest_release", owner=owner, repo=repo),
            ChatResult("octocat/Hello-World has no published releases.", [], "stop", 1300, 20,
                       "qwen/qwen3.8-27b")]


def test_a_repo_without_releases_is_an_answer_not_a_failure(cfg, sentry_capture):
    result, spans, seen = run_plan("v3", hello_plan(), cfg, sentry_capture)
    tool = next(s for s in spans if s.get("gen_ai.tool.name") == "get_latest_release")
    agent = next(s for s in spans if s["sentry.op"] == "gen_ai.invoke_agent")
    assert result.error is None and "no published releases" in result.answer
    assert '"no_release": true' in tool["gen_ai.tool.call.result"]
    assert tool["http.response.status_code"] == 404          # the release call's own status...
    assert tool["parline.outcome"] == "ok" and tool["_status"] == "ok"   # ...but an answer
    assert agent["parline.path.verdict"] == "healthy" and agent["parline.verdict"] != "blind"
    assert seen[-2:] == ["/repos/octocat/Hello-World/releases/latest", "/repos/octocat/Hello-World"]


def test_a_missing_repo_is_still_not_found_in_v3(cfg, sentry_capture):
    _, spans, seen = run_plan("v3", hello_plan(repo="no-such-repo"), cfg, sentry_capture)
    tool = next(s for s in spans if s.get("gen_ai.tool.name") == "get_latest_release")
    assert tool["parline.outcome"] == "notfound" and tool["_status"] == "error"
    assert seen[-1] == "/repos/octocat/no-such-repo"       # it did check, and the repo is absent


def test_v1_keeps_the_raw_404_body(cfg, sentry_capture):
    _, spans, seen = run_plan("v1", hello_plan(), cfg, sentry_capture)
    tool = next(s for s in spans if s.get("gen_ai.tool.name") == "get_latest_release")
    assert tool["parline.outcome"] == "notfound" and tool["_status"] == "ok"   # hidden failure
    assert "/repos/octocat/Hello-World" not in seen                           # no follow-up call


# ------------------------------------------- dropped connections (infrastructure)
def dropping_github(drops: int, path_suffix: str = "/releases/latest"):
    """The fake GitHub, except that the first ``drops`` connections to a path ending with
    ``path_suffix`` never open (as measured from the collection machine on 2026-12-22)."""
    import httpx
    fake, left = github_transport(), {"n": drops}

    def handler(request):
        if request.url.path.endswith(path_suffix) and left["n"] > 0:
            left["n"] -= 1
            raise httpx.ConnectTimeout("no SYN-ACK", request=request)
        return fake.handle_request(request)

    return httpx.MockTransport(handler)


def run_with_drops(cfg, sentry_capture, drops, attempts):
    from dataclasses import replace
    transport, init = sentry_capture
    hook = Parline(replace(cfg, evidence={"repo-scout": set(EVIDENCE_TOOLS)}))
    init(hook, release="repo-scout@v3")
    q = next(x for x in QUESTIONS if x.qid == "rl-vllm")
    tools = GitHubTools("v3", transport=dropping_github(drops), search_interval_s=0,
                        connect_attempts=attempts, connect_backoff_s=0.0)
    RepoScout("v3", Scripted(plan_for("v3", q, 0)), tools).run_many([q])
    sentry_sdk.flush()
    spans = [_attrs(s) | {"_status": s.get("status")} for s in transport.spans()]
    tool = next(s for s in spans if s.get("gen_ai.tool.name") == "get_latest_release")
    agent = next(s for s in spans if s["sentry.op"] == "gen_ai.invoke_agent")
    return tool, agent, tools


def test_dropped_connections_are_retried_labelled_and_not_the_agents_failure(cfg, sentry_capture):
    tool, agent, tools = run_with_drops(cfg, sentry_capture, drops=2, attempts=5)
    assert tool["parline.outcome"] == "ok" and tool["_status"] == "ok"
    assert tool["repo_scout.connect_retries"] == 2 and tools.connect_retries == 2
    assert agent["parline.path.verdict"] == "healthy"


def test_without_retries_the_same_drop_becomes_a_failed_tool_call(cfg, sentry_capture):
    tool, agent, _ = run_with_drops(cfg, sentry_capture, drops=1, attempts=1)
    assert tool["parline.outcome"] == "timeout" and tool["_status"] == "error"
    assert "repo_scout.connect_retries" not in tool
    assert agent["parline.path.verdict"] != "healthy"           # what the retries prevent


def test_the_graders_truth_survives_a_dropped_connection():
    q = next(x for x in QUESTIONS if x.qid == "rl-vllm")
    tools = GitHubTools("v3", transport=dropping_github(1), search_interval_s=0,
                        connect_backoff_s=0.0)
    grader = Grader(tools.latest_tag, [q])
    assert grader.truth[q.expect_repo] and tools.connect_retries == 1


# ----------------------------------------------------------------- runner
@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(run_mod, "ROOT", tmp_path)
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    yield tmp_path
    sentry_sdk.flush()
    sentry_sdk.init(dsn=None)


def test_runner_refuses_live_runs_without_a_dsn(sandbox, capsys):
    assert run_mod.main(["--release", "v3", "--runs", "1"]) == 1
    assert "SENTRY_DSN" in capsys.readouterr().err


@pytest.mark.parametrize("extra", [[], ["--hook", "none"]])
def test_live_runs_refuse_to_start_without_a_github_token(sandbox, monkeypatch, capsys, extra):
    """Anonymous GitHub would rate-limit mid-run and record it as the agent's failure."""
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    built = []
    monkeypatch.setattr(run_mod, "OpenAICompatible", lambda *a, **k: built.append(1))
    assert run_mod.main(["--release", "v1", "--rounds", "1", *extra]) == 1
    assert "GITHUB_TOKEN" in capsys.readouterr().err
    assert not built and not (sandbox / "out").exists()           # nothing spent, nothing written


def test_runner_offline_writes_only_under_out_offline(sandbox):
    assert run_mod.main(["--release", "v3", "--offline", "--runs", "3"]) == 0
    rows = [json.loads(x) for x in open(sandbox / "out" / "offline" / "runs.jsonl")]
    assert len(rows) == 3 and {r["release"] for r in rows} == {"repo-scout@v3"}
    assert {r["environment"] for r in rows} == {"offline"}
    assert not (sandbox / "out" / "runs.jsonl").exists()
    assert (sandbox / "out" / "offline" / "envelopes.jsonl").stat().st_size > 0


def test_runner_sends_no_trace_headers_to_third_party_apis(sandbox, monkeypatch):
    """GitHub and the model provider get no sentry-trace/baggage headers (the baggage would
    carry our release, environment and DSN public key to an API that has no use for them).
    The http.client spans themselves stay: they show network time in the waterfall."""
    import httpx

    real = run_mod.offline.github_transport()
    headers: list[httpx.Headers] = []

    def handler(request):
        headers.append(request.headers)
        return real.handle_request(request)

    monkeypatch.setattr(run_mod.offline, "github_transport", lambda: httpx.MockTransport(handler))
    assert run_mod.main(["--release", "v3", "--offline", "--runs", "2"]) == 0
    assert headers, "the fake GitHub saw no requests"
    leaked = [h for h in headers if "sentry-trace" in h or "baggage" in h]
    assert not leaked, f"{len(leaked)}/{len(headers)} requests carried trace headers"


def test_runner_refuses_to_mix_a_release_twice(sandbox, capsys):
    assert run_mod.main(["--release", "v3", "--offline", "--runs", "1"]) == 0
    assert run_mod.main(["--release", "v3", "--offline", "--runs", "1"]) == 1
    assert "--append" in capsys.readouterr().err
    assert run_mod.main(["--release", "v3", "--offline", "--runs", "1", "--offset", "1",
                         "--append"]) == 0


# ------------------------------------------------------------ --send (wiring)
WIRING = "https://wiring@o0.ingest.sentry.io/2"
MAIN = "https://main@o0.ingest.sentry.io/1"


def test_live_runs_default_to_out_and_take_an_out_dir(sandbox, monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_ENVIRONMENT", "pilot")
    t = run_mod.resolve_target(run_mod.parse_args(["--release", "v1", "--rounds", "1",
                                                   "--out", "out/pilot"]))
    assert (t.out, t.environment, t.dsn) == (sandbox / "out" / "pilot", "pilot", MAIN)
    assert t.release == "repo-scout@v1"
    assert issubclass(t.transport, HttpTransport) and t.transport.envelopes == t.out / "envelopes.jsonl"
    monkeypatch.delenv("SENTRY_ENVIRONMENT")
    t = run_mod.resolve_target(run_mod.parse_args(["--release", "v1", "--runs", "40"]))
    assert (t.out, t.environment) == (sandbox / "out", "challenge")


def test_out_is_refused_for_offline_runs(sandbox):
    with pytest.raises(SystemExit) as e:
        run_mod.main(["--release", "v3", "--offline", "--out", "out/x", "--runs", "1"])
    assert e.value.code == 2
    assert not (sandbox / "out").exists()


# ------------------------------------------------- --fake-github (real model, fake GitHub)
def test_fake_github_refuses_without_a_separate_wiring_dsn(sandbox, monkeypatch, capsys):
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.delenv("SENTRY_DSN_WIRING", raising=False)
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "1"]) == 1
    assert "SENTRY_DSN_WIRING" in capsys.readouterr().err
    monkeypatch.setenv("SENTRY_DSN_WIRING", MAIN)
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "1"]) == 1
    assert "never reach the main project" in capsys.readouterr().err
    assert not (sandbox / "out").exists()


@pytest.mark.parametrize("extra", [["--offline"], ["--out", "out/x"]])
def test_fake_github_is_exclusive_with_offline_and_out(sandbox, extra):
    with pytest.raises(SystemExit) as e:
        run_mod.main(["--release", "v3", "--fake-github", "--runs", "1", *extra])
    assert e.value.code == 2


def test_fake_github_targets_the_wiring_project_as_wiring_llm(sandbox, monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_DSN_WIRING", WIRING)
    t = run_mod.resolve_target(run_mod.parse_args(["--release", "v1", "--fake-github",
                                                   "--rounds", "1"]))
    assert (t.dsn, t.environment, t.out) == (WIRING, "wiring-llm", sandbox / "out" / "wiring-llm")
    assert t.release == "repo-scout-wiring-llm@v1"
    assert issubclass(t.transport, HttpTransport) and t.transport.envelopes == t.out / "envelopes.jsonl"


def test_fake_github_uses_the_live_model_client_and_the_fake_github(sandbox, monkeypatch):
    """The model is whatever OpenAICompatible() returns (here a stand-in), GitHub is the fake,
    and no GITHUB_TOKEN is sent to it even when one is set."""
    import httpx

    from tests.conftest import CaptureTransport
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_DSN_WIRING", WIRING)
    monkeypatch.setenv("GITHUB_TOKEN", "must-not-be-sent")
    q = run_mod.schedule(1, 0)[0]

    class StandIn(Scripted):
        made = 0

        def __init__(self):
            super().__init__(plan_for("v3", q, 0), provider="openrouter")
            StandIn.made += 1

        def close(self):
            pass

    real = run_mod.offline.github_transport()
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return real.handle_request(request)

    real_init = run_mod.sentry_sdk.init
    inits = {}

    def init(**kw):
        if kw.get("dsn") == WIRING:
            inits.update(kw)
            kw["transport"] = CaptureTransport()
        return real_init(**kw)

    monkeypatch.setattr(run_mod, "OpenAICompatible", StandIn)
    monkeypatch.setattr(run_mod.offline, "github_transport", lambda: httpx.MockTransport(handler))
    monkeypatch.setattr(run_mod.sentry_sdk, "init", init)
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "1"]) == 0
    assert StandIn.made == 1 and inits["environment"] == "wiring-llm"
    assert seen and not any("authorization" in r.headers for r in seen)
    rows = [json.loads(x) for x in open(sandbox / "out" / "wiring-llm" / "runs.jsonl")]
    assert len(rows) == 1 and rows[0]["release"] == "repo-scout-wiring-llm@v3"
    assert rows[0]["path_verdict"] == "healthy"


def test_send_requires_offline(sandbox):
    with pytest.raises(SystemExit) as e:
        run_mod.main(["--release", "v3", "--send", "--runs", "1"])
    assert e.value.code == 2


def test_send_refuses_without_a_wiring_dsn(sandbox, monkeypatch, capsys):
    monkeypatch.delenv("SENTRY_DSN_WIRING", raising=False)
    assert run_mod.main(["--release", "v3", "--offline", "--send", "--runs", "1"]) == 1
    assert "SENTRY_DSN_WIRING" in capsys.readouterr().err


def test_send_refuses_the_main_projects_dsn(sandbox, monkeypatch, capsys):
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_DSN_WIRING", MAIN)
    assert run_mod.main(["--release", "v3", "--offline", "--send", "--runs", "1"]) == 1
    assert "never reach the main project" in capsys.readouterr().err
    assert not (sandbox / "out").exists()


def test_send_goes_to_the_wiring_project_only(sandbox, monkeypatch):
    from tests.conftest import CaptureTransport
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_DSN_WIRING", WIRING)
    seen = {}
    real_init = run_mod.sentry_sdk.init

    def init(**kw):
        if kw.get("dsn") == WIRING:                # the runner's init (not fixture teardown)
            seen.update(kw)
            assert issubclass(kw["transport"], HttpTransport)   # real HTTP (plus a copy)...
            kw["transport"] = CaptureTransport()   # ...replaced so the test stays offline
        return real_init(**kw)

    monkeypatch.setattr(run_mod.sentry_sdk, "init", init)
    assert run_mod.main(["--release", "v3", "--offline", "--send", "--runs", "2"]) == 0
    assert seen["dsn"] == WIRING and seen["environment"] == "wiring"
    assert seen["release"] == "repo-scout-wiring@v3"
    rows = [json.loads(x) for x in open(sandbox / "out" / "wiring" / "runs.jsonl")]
    assert len(rows) == 2 and {r["environment"] for r in rows} == {"wiring"}
    assert not (sandbox / "out" / "offline").exists() and not (sandbox / "out" / "runs.jsonl").exists()


def issue_plan():
    from agents.repo_scout.llm import ChatResult, tool_call

    def call(name, **kw):
        return ChatResult(None, [tool_call(name, kw, f"c_{name}")], "tool_calls", 900, 40,
                          "qwen/qwen3.8-27b")
    return [call("search_repos", query="uv"),
            call("search_issues", owner="astral-sh", repo="uv", query="windows support is:open"),
            ChatResult("No open issue about Windows support in astral-sh/uv was found.", [],
                       "stop", 1300, 20, "qwen/qwen3.8-27b")]


def no_issues(request):
    import httpx
    if request.url.path == "/search/issues":
        return httpx.Response(200, json={"total_count": 0, "incomplete_results": False,
                                         "items": []})
    return None


@pytest.mark.parametrize("release", ["v1", "v3"])
def test_an_issue_search_with_no_matches_is_an_answer_not_a_failure(cfg, sentry_capture, release):
    """Review finding: GitHub answering an issue search with zero matches (HTTP 200) was
    classified ``empty``, so "no open issue" counted as ungrounded: path broken, blind spend."""
    result, spans, _ = run_plan(release, issue_plan(), cfg, sentry_capture, respond=no_issues)
    tool = next(s for s in spans if s.get("gen_ai.tool.name") == "search_issues")
    agent = next(s for s in spans if s["sentry.op"] == "gen_ai.invoke_agent")
    assert result.error is None and tool["gen_ai.tool.call.result"] == "[]"
    assert tool["parline.outcome"] == "ok"
    assert agent["parline.path.verdict"] == "healthy" and agent["parline.verdict"] != "blind"


def test_an_issue_search_of_a_missing_repo_is_still_a_failure(cfg, sentry_capture):
    plan = issue_plan()
    plan[1].tool_calls[0]["function"]["arguments"] = json.dumps(
        {"owner": "astral", "repo": "uv", "query": "windows"})            # GitHub says 422
    _, spans, _ = run_plan("v1", plan, cfg, sentry_capture)
    tool = next(s for s in spans if s.get("gen_ai.tool.name") == "search_issues")
    agent = next(s for s in spans if s["sentry.op"] == "gen_ai.invoke_agent")
    assert tool["parline.outcome"] != "ok" and agent["parline.path.verdict"] == "broken"


@pytest.mark.parametrize("arguments, outcome", [
    ({"query": "uv"}, "ok"),                   # an object, not a JSON string: used as is
    (5, "invalid"),                            # neither: the tool says so, the run goes on
])
def test_tool_arguments_that_are_not_a_json_string_never_crash_the_run(
        cfg, sentry_capture, arguments, outcome):
    """Review finding: ``json.loads`` on a dict raises TypeError, which escaped the agent loop,
    so the run crashed and was recorded as blind spend for a healthy turn."""
    plan = issue_plan()
    plan[0].tool_calls[0]["function"]["arguments"] = arguments
    result, spans, _ = run_plan("v3", plan, cfg, sentry_capture, respond=no_issues)
    tool = next(s for s in spans if s.get("gen_ai.tool.name") == "search_repos")
    assert result.error is None
    assert tool["parline.outcome"] == outcome


# ------------------------------------------- live runs keep a local copy of what they send
def _span_envelope(env: str = "challenge"):
    from sentry_sdk.envelope import Envelope, Item, PayloadRef
    payload = {"items": [{"trace_id": "t" * 32, "span_id": "s" * 16, "name": "invoke_agent scout",
                          "attributes": {"sentry.environment": {"value": env, "type": "string"}}}]}
    return Envelope(items=[Item(payload=PayloadRef(json=payload), type="span")])


@pytest.fixture
def sent(monkeypatch):
    """What reached the SDK's HTTP transport, which never opens a connection here."""
    seen: list = []
    monkeypatch.setattr(HttpTransport, "capture_envelope", lambda self, env: seen.append(env))
    return seen


def _tee(path):
    sentry_sdk.init(dsn=WIRING, transport=run_mod.tee_transport(path))
    return sentry_sdk.get_client().transport


def test_a_sending_run_keeps_a_local_copy_and_still_sends(sandbox, sent):
    path = sandbox / "out" / "pilot-2" / "envelopes.jsonl"
    transport = _tee(path)
    transport.capture_envelope(_span_envelope())
    assert len(sent) == 1                                          # Sentry got it
    [line] = path.read_text().splitlines()                         # and so did the file
    row = json.loads(line)
    assert row["type"] == "span" and row["payload"]["items"][0]["name"] == "invoke_agent scout"


def test_the_copy_has_the_offline_format(sandbox, sent):
    """site_data.py reads both with one parser."""
    tee, offline_copy = sandbox / "tee.jsonl", sandbox / "file.jsonl"
    _tee(tee).capture_envelope(_span_envelope())
    run_mod.FileTransport(offline_copy).capture_envelope(_span_envelope())
    assert tee.read_text() == offline_copy.read_text()


def test_a_failed_local_copy_never_stops_the_send(sandbox, sent, capsys):
    blocker = sandbox / "not-a-dir"
    blocker.write_text("")
    transport = _tee(blocker / "envelopes.jsonl")                  # its parent is a file
    transport.capture_envelope(_span_envelope())
    transport.capture_envelope(_span_envelope())
    assert len(sent) == 2
    assert capsys.readouterr().err.count("local copy of the spans failed") == 1   # said once


def test_a_fake_github_run_keeps_its_spans_next_to_its_run_log(sandbox, monkeypatch, sent):
    """End to end through main(): the real-model wiring check writes envelopes.jsonl beside
    runs.jsonl, and every span in it is the one that went to the wiring project."""
    import httpx
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_DSN_WIRING", WIRING)
    q = run_mod.schedule(1, 0)[0]

    class StandIn(Scripted):
        def __init__(self):
            super().__init__(plan_for("v3", q, 0), provider="openrouter")

        def close(self):
            pass

    real = run_mod.offline.github_transport()
    monkeypatch.setattr(run_mod, "OpenAICompatible", StandIn)
    monkeypatch.setattr(run_mod.offline, "github_transport",
                        lambda: httpx.MockTransport(real.handle_request))
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "1"]) == 0
    folder = sandbox / "out" / "wiring-llm"
    rows = [json.loads(x) for x in (folder / "envelopes.jsonl").read_text().splitlines()]
    spans = [i for r in rows if r["type"] == "span" for i in r["payload"]["items"]]
    agent = [x for x in spans if x["attributes"].get("sentry.op", {}).get("value") == "gen_ai.invoke_agent"]
    assert len(agent) == 1 and "parline.verdict" in agent[0]["attributes"]
    assert {x["attributes"]["sentry.environment"]["value"] for x in spans} == {"wiring-llm"}
    assert sum(len(e.items) for e in sent) == len(rows)            # the copy is exactly what was sent


@pytest.mark.parametrize("code", ["HTTP402", "HTTP401", "HTTP403"])
def test_an_account_refusal_stops_the_collection_at_once(sandbox, monkeypatch, sent, capsys, code):
    """Out of credit (402) or a bad key (401/403), every later run would fail the same way and
    be logged as the agent's crash. The runner stops after the first and says why."""
    import httpx

    from agents.repo_scout.llm import LLMError
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_DSN_WIRING", WIRING)

    class Refusing(Scripted):
        def __init__(self):
            super().__init__([LLMError(code, f"model endpoint returned {code[4:]}: "
                                             "This request requires more credits")] * 5,
                             provider="openrouter")

        def close(self):
            pass

    real = run_mod.offline.github_transport()
    monkeypatch.setattr(run_mod, "OpenAICompatible", Refusing)
    monkeypatch.setattr(run_mod.offline, "github_transport",
                        lambda: httpx.MockTransport(real.handle_request))
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "5"]) == 1
    rows = (sandbox / "out" / "wiring-llm" / "runs.jsonl").read_text().splitlines()
    assert len(rows) == 1                                    # not five crashes
    err = capsys.readouterr().err
    assert "refused the call" in err and code in err and "not the agent" in err


def test_other_model_errors_do_not_stop_the_collection(sandbox, monkeypatch, sent):
    """A 500 or a malformed body is one run's crash, kept and labelled (spec 8): carry on."""
    import httpx

    from agents.repo_scout.llm import LLMError
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_DSN_WIRING", WIRING)

    class Flaky(Scripted):
        def __init__(self):
            super().__init__([LLMError("HTTP500", "model endpoint returned 500")] * 3,
                             provider="openrouter")

        def close(self):
            pass

    real = run_mod.offline.github_transport()
    monkeypatch.setattr(run_mod, "OpenAICompatible", Flaky)
    monkeypatch.setattr(run_mod.offline, "github_transport",
                        lambda: httpx.MockTransport(real.handle_request))
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "3"]) == 0
    assert len((sandbox / "out" / "wiring-llm" / "runs.jsonl").read_text().splitlines()) == 3


def _stand_in(monkeypatch, replies, calls_left=None):
    """The real-model wiring check with a scripted model in place of OpenRouter. ``calls_left``:
    what ``free_calls_left()`` answers before each run (a free model), or None (a paid one)."""
    import httpx
    monkeypatch.setenv("SENTRY_DSN", MAIN)
    monkeypatch.setenv("SENTRY_DSN_WIRING", WIRING)
    left = list(calls_left) if calls_left is not None else None

    class StandIn(Scripted):
        def __init__(self):
            super().__init__(list(replies), provider="openrouter")

        def free_calls_left(self):
            return None if left is None else left.pop(0)

        def close(self):
            pass

    real = run_mod.offline.github_transport()
    monkeypatch.setattr(run_mod, "OpenAICompatible", StandIn)
    monkeypatch.setattr(run_mod.offline, "github_transport",
                        lambda: httpx.MockTransport(real.handle_request))


def test_a_provider_that_stays_busy_stops_the_collection(sandbox, monkeypatch, sent, capsys):
    """A 429 that outlasted llm.py's waits: the next run would be refused too. One crash is
    logged (the run it hit), then the runner stops with the command to resume (exit 75)."""
    from agents.repo_scout.llm import LLMError
    _stand_in(monkeypatch, [LLMError("HTTP429", "model endpoint returned 429 (still refused "
                                                "after 5 waits): rate-limited upstream")] * 5)
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "5"]) == run_mod.EX_TEMPFAIL
    assert len((sandbox / "out" / "wiring-llm" / "runs.jsonl").read_text().splitlines()) == 1
    err = capsys.readouterr().err
    assert "kept refusing" in err and "not the agent" in err and "--offset 1 --append" in err


def test_the_daily_free_cap_stops_before_a_run_it_would_cut_off(sandbox, monkeypatch, sent,
                                                                capsys):
    """43 then 9 calls left: two runs (a run can make up to --max-steps 8 calls). Then 7:
    stop before the third, so no run is left half done and logged as the agent's failure."""
    q = run_mod.schedule(3, 0)
    plans = [step for i, x in enumerate(q) for step in plan_for("v3", x, i)]
    _stand_in(monkeypatch, plans, calls_left=[43, 9, 7])
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "3"]) == run_mod.EX_TEMPFAIL
    rows = (sandbox / "out" / "wiring-llm" / "runs.jsonl").read_text().splitlines()
    assert len(rows) == 2 and all(json.loads(r)["verdict"] for r in rows)
    err = capsys.readouterr().err
    assert "stopped before run 3: 7 free model calls left today" in err
    assert "00:00 UTC (05:30 IST)" in err and "--offset 2 --append" in err


def test_a_paid_model_never_stops_for_the_free_cap(sandbox, monkeypatch, sent):
    q = run_mod.schedule(2, 0)
    _stand_in(monkeypatch, [s for i, x in enumerate(q) for s in plan_for("v3", x, i)])
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "2"]) == 0


def test_resume_continues_each_release_where_its_log_stops(sandbox, monkeypatch, sent, capsys):
    q = run_mod.schedule(3, 0)
    _stand_in(monkeypatch, [s for i, x in enumerate(q[:2]) for s in plan_for("v3", x, i)])
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "2"]) == 0
    capsys.readouterr()
    _stand_in(monkeypatch, plan_for("v3", q[2], 2))
    assert run_mod.main(["--release", "v3", "--fake-github", "--runs", "1", "--resume"]) == 0
    out = capsys.readouterr().out
    assert "1 runs from index 2" in out and f"   3 {q[2].qid}" in out
    assert len((sandbox / "out" / "wiring-llm" / "runs.jsonl").read_text().splitlines()) == 3


def test_resume_refuses_an_explicit_offset(capsys):
    with pytest.raises(SystemExit):
        run_mod.parse_args(["--release", "v3", "--resume", "--offset", "4"])
    assert "--resume sets the offset itself" in capsys.readouterr().err


def _endpoints(n):
    import httpx
    body = {"data": {"id": "nvidia/nemotron-3.5-lightning", "endpoints": [
        {"provider_name": f"Host{i}", "tag": f"host{i}", "quantization": "bf16",
         "pricing": {"prompt": f"0.0000000{2 + i}", "completion": "0.0000001"},
         "uptime_last_30m": 100} for i in range(n)]}}
    return httpx.MockTransport(lambda request: httpx.Response(200, json=body))


def test_live_prices_are_fetched_before_the_first_run(tmp_path):
    """A free model is priced as its paid namesake, from one quote fetched up front and saved
    where the hook's price feed reads it."""
    from parline.config import FeedConfig
    from parline.pricing.feed import PriceFeed
    cache = tmp_path / "prices.json"
    line = run_mod.warm_prices("nvidia/nemotron-3.5-lightning:free", cache, _endpoints(5))
    assert "live, nvidia/nemotron-3.5-lightning at the market of 5 hosts" in line
    hook_feed = PriceFeed(FeedConfig(live=True, cache_path=str(cache)))   # as the hook builds it
    assert len(hook_feed.quote("nvidia/nemotron-3.5-lightning").venues) == 5


def test_a_failed_price_fetch_says_the_snapshot_is_used(tmp_path):
    import httpx
    down = httpx.MockTransport(lambda request: httpx.Response(503))
    line = run_mod.warm_prices("nvidia/nemotron-3.5-lightning:free", tmp_path / "p.json", down)
    assert "failed" in line and "bundled snapshot" in line


def test_an_unknown_model_is_said_to_stay_unpriced(tmp_path):
    line = run_mod.warm_prices("acme/house-model-v9", tmp_path / "p.json", _endpoints(1))
    assert "not in the price catalog" in line
