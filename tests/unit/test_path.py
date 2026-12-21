"""Spec 6.3 / 6.4: signatures and motifs."""

import re

import pytest

from parline.path.motifs import analyse, dead_tools, detect_motifs, verdict
from parline.path.signature import bucket, build_signature, fold_cycles, path_id, run_length

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("n,b", [(1, "1"), (2, "2"), (3, "3-5"), (5, "3-5"), (6, "6+"), (40, "6+")])
def test_bucket(n, b):
    assert bucket(n) == b


def test_run_length():
    assert run_length(["a", "a", "b", "a"]) == [("a", 2), ("b", 1), ("a", 1)]


def test_fold_cycles():
    assert fold_cycles([("a", 1), ("b", 1)] * 3) == ["(a|b)x3-5"]
    assert fold_cycles([("a", 2), ("b", 1)]) == ["ax2", "b"]


def test_spec_example(steps):
    s = (steps().chat().tool("get_latest_release", "notfound").chat()
         .tool("get_latest_release", "notfound").chat().tool("search_repos", "ok").chat()
         .tool("get_latest_release", "ok").answer().done())
    assert build_signature(s) == ("get_latest_release:notfoundx2 > search_repos:ok > "
                                  "get_latest_release:ok > =>answer")


def test_loop_length_does_not_change_signature(steps):
    def loop(n):
        b = steps().chat()
        for _ in range(n):
            b.tool("search_repos", "ratelimit").chat()
        return b.done()
    assert build_signature(loop(7)) == build_signature(loop(40))


def test_terminals(steps):
    assert build_signature(steps().answer().done()) == "=>answer"
    assert build_signature(steps().chat(outcome="toolcall").done()).endswith("=>budget")
    assert build_signature(steps().tool("x").done()).endswith("=>nomodel")


def test_path_id_shape_and_agent_scoping():
    pid = path_id("repo-scout", "=>answer")
    assert re.fullmatch(r"pp_[0-9a-f]{10}", pid)
    assert pid != path_id("other-agent", "=>answer")
    assert pid == path_id("repo-scout", "=>answer")


# ------------------------------------------------------------------ motifs
def M(s, **kw):
    return detect_motifs(s, build_signature(s), **kw)


def test_healthy(steps):
    s = steps().chat().tool("search_repos").chat().tool("get_latest_release").answer().done()
    assert M(s) == () and verdict(M(s)) == "healthy"


def test_retry_loop_and_dead_tool(steps):
    s = (steps().chat().tool("get_latest_release", "notfound", "a").chat()
         .tool("get_latest_release", "notfound", "b").chat()
         .tool("get_latest_release", "notfound", "c").answer().done())
    m = M(s)
    assert {"retry_loop", "arg_guessing", "dead_tool", "answered_without_data"} <= set(m)
    assert m[0] == "answered_without_data"           # broken motifs first
    assert verdict(m) == "broken"
    assert dead_tools(s) == ("get_latest_release",)


def test_same_args_retry_needs_nonempty_args(steps):
    s = steps().chat().tool("x", "timeout", "k").chat().tool("x", "ok", "k").answer().done()
    assert "same_args_retry" in M(s)
    s2 = steps().chat().tool("x", "timeout", "").chat().tool("x", "ok", "").answer().done()
    assert "same_args_retry" not in M(s2)


def test_oscillation(steps):
    b = steps().chat()
    for _ in range(3):
        b.tool("search_repos", "ok").chat().tool("get_readme", "ok").chat()
    s = b.answer().done()
    assert "oscillation" in M(s) and verdict(M(s)) == "degraded"


def test_ungrounded_answer_only_with_evidence_tools(steps):
    s = steps().chat().tool("search_repos").chat().tool("get_readme").answer().done()
    assert "ungrounded_answer" in M(s, evidence_tools={"get_latest_release"})
    assert "ungrounded_answer" not in M(s)


def test_crash_from_agent_status(steps):
    s = steps().chat().tool("x").answer().done()
    assert M(s, agent_status="internal_error")[0] == "crash"


def test_silent_and_budget(steps):
    assert "silent_end" in M(steps().chat(outcome="silent").done())
    assert "budget_exhausted" in M(steps().chat().tool("x").chat(outcome="toolcall").done())
    assert "budget_exhausted" in M(steps().chat(outcome="truncated").done())


def test_analyse_counts_hidden_failures(steps):
    s = (steps().chat().tool("get_latest_release", "notfound", status="ok").chat()
         .tool("get_latest_release", "error", status="internal_error").chat()
         .tool("get_latest_release", "ok").answer().done())
    r = analyse("repo-scout", s)
    assert (r.tool_calls, r.failed_tool_calls, r.hidden_failures) == (3, 2, 1)
    assert r.terminal == "answer" and r.path_id.startswith("pp_")
