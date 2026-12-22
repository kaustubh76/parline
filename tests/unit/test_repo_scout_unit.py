"""Repo Scout pieces that need no Sentry: model client parsing, tool behaviour per release,
rate-limit handling, pacing, and the grader."""

import json

import httpx
import pytest

from agents.repo_scout import tools as tools_mod
from agents.repo_scout.grade import Grader, cites, tag_forms
from agents.repo_scout.llm import LLMError, OpenAICompatible, Scripted, parse_completion
from agents.repo_scout.offline import REPOS, github_transport, plan_for
from agents.repo_scout.questions import QUESTIONS
from agents.repo_scout.tools import GitHubTools, ToolError, _Pacer, rate_limit_wait

pytestmark = pytest.mark.unit

OPENROUTER_BODY = {
    "id": "gen-1", "model": "qwen/qwen3.8-27b", "provider": "DeepInfra",
    "choices": [{"finish_reason": "tool_calls", "message": {
        "role": "assistant", "content": None,
        "tool_calls": [{"id": "c1", "type": "function",
                        "function": {"name": "search_repos", "arguments": '{"query": "vllm"}'}}]}}],
    "usage": {"prompt_tokens": 812, "completion_tokens": 31, "cost": 0.0000593},
}


# ------------------------------------------------------------------ model client
def test_parse_openrouter_completion_reads_host_and_bill():
    r = parse_completion(OPENROUTER_BODY, "x")
    assert (r.served_by, r.billed_usd, r.tokens_in, r.tokens_out) == ("DeepInfra", 0.0000593, 812, 31)
    assert r.tool_calls[0]["function"]["name"] == "search_repos" and r.finish_reason == "tool_calls"


def test_client_requests_usage_accounting_only_from_openrouter(monkeypatch):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=OPENROUTER_BODY)

    monkeypatch.setenv("LLM_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("LLM_MODEL", "qwen/qwen3.8-27b")
    for provider, expect in (("openrouter", {"include": True}), ("vllm", None)):
        monkeypatch.setenv("LLM_PROVIDER", provider)
        OpenAICompatible(httpx.MockTransport(handler)).chat([{"role": "user", "content": "hi"}], [])
        assert seen[-1].get("usage") == expect
    assert seen[-1]["temperature"] == 0.2 and seen[-1]["max_tokens"] == 700


def test_client_errors_are_typed(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://x")
    monkeypatch.setenv("LLM_MODEL", "m")
    c = OpenAICompatible(httpx.MockTransport(lambda r: httpx.Response(502, text="bad gateway")))
    with pytest.raises(LLMError) as e:
        c.chat([], [])
    assert e.value.kind == "HTTP502"
    c = OpenAICompatible(httpx.MockTransport(lambda r: httpx.Response(200, json={"choices": []})))
    with pytest.raises(LLMError, match="unexpected"):
        c.chat([], [])


def test_client_refuses_without_configuration(monkeypatch):
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    with pytest.raises(ValueError, match="LLM_BASE_URL"):
        OpenAICompatible()


def test_scripted_plays_back_then_raises():
    s = Scripted([parse_completion(OPENROUTER_BODY, "x"), LLMError("HTTP502", "down")])
    assert s.chat([], []).served_by == "DeepInfra"
    with pytest.raises(LLMError):
        s.chat([], [])
    with pytest.raises(LLMError, match="PlanExhausted|only"):
        s.chat([], [])


# ----------------------------------------------------------------------- tools
def gh(release, transport=None):
    return GitHubTools(release, transport=transport or github_transport(), search_interval_s=0)


def test_v1_returns_githubs_error_body_as_a_result():
    out = gh("v1").get_latest_release("vllm", "vllm")
    assert out["message"] == "Not Found"


def test_v2_raises_a_hint_the_model_can_act_on():
    with pytest.raises(ToolError) as e:
        gh("v2").get_latest_release("vllm", "vllm")
    assert e.value.kind == "NotFound" and "search_repos" in str(e.value)


def test_names_are_validated_before_they_reach_a_url():
    with pytest.raises(ToolError, match="owner"):
        gh("v1").get_latest_release("../../user", "x")


def test_readme_limit_follows_the_release():
    assert len(gh("v2").get_readme("vllm-project", "vllm")) <= 1500


def test_schemas_are_terse_only_in_v1():
    v1 = {s["function"]["name"]: s["function"]["description"] for s in gh("v1").schemas()}
    v3 = {s["function"]["name"]: s["function"]["description"] for s in gh("v3").schemas()}
    assert len(v1["search_repos"]) < len(v3["search_repos"]) and "FIRST" in v3["search_repos"]


def test_rate_limit_is_waited_out_and_repeated_once(monkeypatch):
    slept, n = [], iter(range(10))

    def handler(request):
        if next(n) == 0:
            return httpx.Response(429, json={"message": "API rate limit exceeded"},
                                  headers={"Retry-After": "3"})
        return httpx.Response(200, json={"items": [], "total_count": 0})

    monkeypatch.setattr(tools_mod.time, "sleep", slept.append)
    t = gh("v2", httpx.MockTransport(handler))
    assert t.search_repos("x") == []
    assert slept == [3.0] and t._waited == 3.0


def test_permission_403_is_not_a_rate_limit():
    r = httpx.Response(403, json={"message": "Resource not accessible by integration"})
    assert rate_limit_wait(r) is None
    r = httpx.Response(403, json={"message": "x"}, headers={"x-ratelimit-remaining": "0",
                                                             "x-ratelimit-reset": "1000"})
    assert rate_limit_wait(r, now=990.0) == 10.0


def test_pacer_spaces_calls():
    now, slept = [0.0], []

    def sleep(s):
        slept.append(s)
        now[0] += s

    p = _Pacer(2.1, clock=lambda: now[0], sleep=sleep)
    p.wait()
    now[0] += 0.5
    p.wait()
    p.wait()
    assert slept == pytest.approx([1.6, 2.1])


# ------------------------------------------------------------------- offline
def test_offline_v1_guess_succeeds_when_owner_equals_repo():
    ollama = next(q for q in QUESTIONS if q.qid == "rl-ollama")
    plan = plan_for("v1", ollama, 0)
    assert len(plan) == 2 and plan[0].tool_calls[0]["function"]["name"] == "get_latest_release"


def test_offline_world_covers_every_question():
    assert {q.expect_repo.lower() for q in QUESTIONS} <= set(REPOS)


# --------------------------------------------------------------------- grader
@pytest.mark.parametrize("answer,tag,ok", [
    ("The latest release is v0.13.0.", "v0.13.0", True),
    ("uv 0.9.18 was released on ...", "0.9.18", True),
    ("Bun v1.3.5 is the latest.", "bun-v1.3.5", True),
    ("llama.cpp b7412", "b7412", True),
    ("The latest release is v0.13.0.", "v0.13.1", False),
    ("Version 10.13.0 is out", "0.13.0", False),
    ("Version 0.13.0.1 is out", "0.13.0", False),
])
def test_grader_matches_whole_versions_only(answer, tag, ok):
    assert cites(answer, tag) is ok


def test_tag_forms():
    assert {"bun-v1.3.5", "1.3.5"} <= tag_forms("bun-v1.3.5")


def test_grader_skips_issue_questions_and_unknown_tags():
    g = Grader(lambda repo: None if "uv" in repo else "v1.0.0", QUESTIONS)
    issue = next(q for q in QUESTIONS if q.task == "issue_search")
    uv = next(q for q in QUESTIONS if q.qid == "rl-uv")
    vllm = next(q for q in QUESTIONS if q.qid == "rl-vllm")
    assert g(issue, "yes") is None and g(uv, "0.1") is None and g(vllm, "it is v1.0.0") is True


def test_parse_completion_turns_object_arguments_into_a_json_string():
    """Some OpenAI-compatible servers send ``function.arguments`` as an object. The history the
    agent sends back must use the standard string form."""
    import json

    from agents.repo_scout.llm import parse_completion
    body = {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "c1", "type": "function",
         "function": {"name": "search_repos", "arguments": {"query": "uv"}}}]},
        "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
    tc = parse_completion(body, "m").tool_calls[0]
    assert json.loads(tc["function"]["arguments"]) == {"query": "uv"}
