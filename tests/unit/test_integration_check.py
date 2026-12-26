"""tools/integration_check.py: the reconciliation is pure and checked here, offline. The live
run (a real model through Sentry's OpenAI Agents SDK integration) is the tool itself."""

import importlib.util
import sys
from pathlib import Path

import pytest

_TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(_TOOLS))
_spec = importlib.util.spec_from_file_location("integration_check", _TOOLS / "integration_check.py")
assert _spec and _spec.loader
ic = importlib.util.module_from_spec(_spec)
sys.modules["integration_check"] = ic
_spec.loader.exec_module(ic)

pytestmark = pytest.mark.unit

T1, T2, T3 = "a" * 32, "b" * 32, "c" * 32


def run(scenario, agent, trace, verdict, signature, failed=0, errors=0, mid=0.0004,
        path="healthy"):
    return ic.LocalRun(scenario, agent, trace, verdict, signature, path, failed, errors, mid, mid)


GOOD = [
    run("answer", "scout", T1, "no_par_yet", "get_latest_release:ok > =>answer"),
    run("notfound", "scout", T2, "blind", "get_latest_release:notfound > =>answer", failed=1,
        path="broken"),
    run("handoff", "triage", T3, "no_par_yet", "=>handoff", mid=0.0001),
    run("handoff", "scout", T3, "no_par_yet", "get_latest_release:ok > =>answer"),
]


def sentry_rows(runs):
    agents = [{"trace": r.trace_id, "gen_ai.agent.name": r.agent, "parline.verdict": r.verdict,
               "parline.path.signature": r.signature, "count()": 1} for r in runs]
    mids: dict[str, float] = {}
    for r in runs:
        mids[r.trace_id] = mids.get(r.trace_id, 0.0) + (r.cost_mid or 0.0)
    chats = [{"trace": t, "count()": 2, "sum(tags[parline.cost.mid,number])": m,
              "sum(tags[parline.cost.paid,number])": 0} for t, m in mids.items()]
    tools = [{"trace": T1, "parline.outcome": "ok", "count()": 1},
             {"trace": T2, "parline.outcome": "notfound", "count()": 1},
             {"trace": T3, "parline.outcome": "ok", "count()": 1}]
    issues = [{"issue": "WIRING-9", "title": "[scout/release_lookup] blind spend: the run failed "
               "and $0.0004 bought nothing", "count()": 1}]
    return agents, chats, tools, issues


def failed(checks):
    return [c.name for c in checks if not c.ok]


def test_the_expected_outcomes_pass():
    assert failed(ic.local_checks(GOOD)) == []
    assert failed(ic.sentry_checks(GOOD, *sentry_rows(GOOD))) == []


def test_a_404_read_as_ok_fails_the_check():
    runs = [*GOOD]
    runs[1] = run("notfound", "scout", T2, "no_par_yet", "get_latest_release:ok > =>answer")
    assert set(failed(ic.local_checks(runs))) == {
        "notfound/scout: 404 body read as notfound", "notfound/scout: a hidden failure (span status ok)",
        "notfound/scout: blind"}


def test_a_handoff_read_as_running_out_of_steps_fails():
    runs = [*GOOD]
    runs[2] = run("handoff", "triage", T3, "blind", "=>budget", path="broken")
    assert set(failed(ic.local_checks(runs))) == {"handoff/triage: ends in a handoff",
                                                  "handoff/triage: not a failure"}


def test_a_missing_run_or_unpriced_calls_fail():
    assert "handoff: runs" in failed(ic.local_checks(GOOD[:3]))
    runs = [*GOOD]
    runs[0] = run("answer", "scout", T1, "unpriced", "get_latest_release:ok > =>answer", mid=None)
    assert "answer/scout: model calls priced" in failed(ic.local_checks(runs))


def test_sentry_must_hold_what_the_hook_wrote():
    agents, chats, tools, issues = sentry_rows(GOOD)
    agents[0]["parline.verdict"] = "on_par"                      # changed on the way
    chats[1]["sum(tags[parline.cost.mid,number])"] += 1e-6       # a cost that does not match
    assert set(failed(ic.sentry_checks(GOOD, agents, chats, tools, []))) == {
        "sentry answer/scout: verdict and path as the hook wrote them",
        "sentry notfound: market cost on the model spans",
        "sentry: a Blind spend issue event for each blind run"}


def test_a_billed_cost_would_mean_the_integration_gap_closed():
    agents, chats, tools, issues = sentry_rows(GOOD)
    chats[0]["sum(tags[parline.cost.paid,number])"] = 0.0003
    assert failed(ic.sentry_checks(GOOD, agents, chats, tools, issues)) == [
        "sentry: no billed cost on integration spans (sentry-python#8497)"]


def test_an_agent_span_that_never_arrived_is_named():
    agents, chats, tools, issues = sentry_rows(GOOD)
    assert "sentry handoff/triage: agent span stored" in failed(
        ic.sentry_checks(GOOD, [a for a in agents if a["gen_ai.agent.name"] != "triage"],
                         chats, tools, issues))


def test_it_sends_to_the_wiring_project_only():
    with pytest.raises(SystemExit, match="wiring project only"):
        ic.wiring_dsn({"SENTRY_DSN": "https://k@o0.ingest.sentry.io/1"})
    with pytest.raises(SystemExit, match="never reach the main project"):
        ic.wiring_dsn({"SENTRY_DSN": "https://k@o0.ingest.sentry.io/1",
                       "SENTRY_DSN_WIRING": "https://k@o0.ingest.sentry.io/1"})
    assert ic.wiring_dsn({"SENTRY_DSN_WIRING": "https://w@o0.ingest.sentry.io/2"}).endswith("/2")


def test_env_file_is_read_and_the_process_environment_wins(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text('# comment\nLLM_MODEL="qwen/x"\nSENTRY_ORG=acme\n')
    monkeypatch.setenv("SENTRY_ORG", "other")
    env = ic.read_env(tmp_path / ".env")
    assert env["LLM_MODEL"] == "qwen/x" and env["SENTRY_ORG"] == "other"


def test_the_report_counts_what_passed():
    text = ic.render([ic.Check("a", True, "x"), ic.Check("b", False, "y")], {"release": "r@1"})
    assert "| b | FAIL | y |" in text and "1/2 checks pass." in text and "- release: r@1" in text
