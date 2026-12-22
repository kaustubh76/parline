"""tools/sentry_check.py: the pure reconciliation (no CLI, no network)."""

import importlib.util
import sys
from pathlib import Path

import pytest

from tests.unit.test_detect import rec

pytestmark = pytest.mark.unit
_spec = importlib.util.spec_from_file_location(
    "sentry_check", Path(__file__).resolve().parents[2] / "tools" / "sentry_check.py")
sc = importlib.util.module_from_spec(_spec)
sys.modules["sentry_check"] = sc            # dataclasses resolve their module while defined
_spec.loader.exec_module(sc)

REL = "repo-scout@v2"


def runs():
    ok = rec("v2", 0.002, True, i=1, environment="wiring", conversation_id="c1",
             components={"failure": 0.0, "waste": 0.0004, "detour": 0.0, "bloat": 0.0, "provider": 0.0},
             ratio=2.5, verdict="far_over_par", top_span="ok-top", trace_id="t1" * 16)
    blind = rec("v2", 0.003, False, i=2, environment="wiring", conversation_id="c1",
                top_span="blind-top", trace_id="t2" * 16)
    blind.extra.update(hidden_tool_failures=2, regression_baseline="repo-scout@v1")
    other_env = rec("v2", 9.0, True, i=3, environment="challenge")
    return [ok, blind, other_env]


def sentry_rows(**override):
    agent = [
        {"release": REL, "parline.verdict": "far_over_par", "count()": 1,
         "sum(tags[parline.cost.actual,number])": 0.002, "sum(tags[parline.c.waste,number])": 0.0004,
         "sum(tags[parline.c.failure,number])": 0.0, "sum(tags[parline.c.detour,number])": 0.0,
         "sum(tags[parline.c.bloat,number])": 0.0, "sum(tags[parline.c.provider,number])": 0.0},
        {"release": REL, "parline.verdict": "blind", "count()": 1,
         "sum(tags[parline.cost.actual,number])": 0.003, "sum(tags[parline.c.failure,number])": 0.003,
         "sum(tags[parline.c.waste,number])": 0.0, "sum(tags[parline.c.detour,number])": 0.0,
         "sum(tags[parline.c.bloat,number])": 0.0, "sum(tags[parline.c.provider,number])": 0.0},
    ]
    issues = [  # one row per (issue, title variant): the tool must add them up
        {"issue": "P-1", "title": "[repo-scout/release_lookup] blind spend: the run failed and $0.0030 bought nothing", "count()": 1},
        {"issue": "P-2", "title": "[repo-scout/release_lookup] 2.5x par: $0.0012 over par, mostly retries that bought nothing", "count()": 1},
        {"issue": "P-3", "title": "Spend Regression [repo-scout/release_lookup]: spend per successful run +∞% in repo-scout@v2", "count()": 1},
    ]
    data = {"agent": agent, "hidden": [{"count()": 2}], "issues": issues,
            "conversations": [{"conversationId": "c1"}]}
    data.update(override)
    return sc.observed_from(data["agent"], data["hidden"], data["issues"], data["conversations"])


def test_expectations_come_from_the_requested_environment_only():
    exp = sc.expected_from(runs(), "wiring")
    assert exp.runs == {f"{REL}|far_over_par": 1, f"{REL}|blind": 1}
    assert exp.money[f"{REL}|parline.cost.actual"] == pytest.approx(0.005)
    assert (exp.blind_events, exp.over_par_events, exp.hidden_failures) == (1, 1, 2)
    assert exp.regressions == ["repo-scout/release_lookup|repo-scout@v2"]
    assert exp.top_spans == {"t1" * 16: "ok-top", "t2" * 16: "blind-top"}
    with pytest.raises(ValueError):
        sc.expected_from(runs(), "nowhere")


def test_everything_matching_passes():
    checks = sc.reconcile(sc.expected_from(runs(), "wiring"), sentry_rows())
    assert all(c.ok for c in checks), [c for c in checks if not c.ok]


def test_a_missing_run_a_wrong_sum_and_a_missing_issue_all_fail():
    obs = sentry_rows(agent=sentry_rows().runs and [
        {"release": REL, "parline.verdict": "blind", "count()": 1,
         "sum(tags[parline.cost.actual,number])": 0.0031}], issues=[], hidden=[{"count()": 1}])
    failed = {c.name for c in sc.reconcile(sc.expected_from(runs(), "wiring"), obs) if not c.ok}
    assert f"runs {REL} / far_over_par" in failed
    assert f"sum {REL} / parline.cost.actual" in failed
    assert {"hidden tool failures", "blind-spend issue events", "over-par issue events"} <= failed
    assert any(n.startswith("Spend Regression issue") for n in failed)


def test_unexpected_runs_in_sentry_are_reported():
    extra = sentry_rows().runs | {f"{REL}|on_par": 4}
    obs = sc.Observed(extra, sentry_rows().money, 2, sentry_rows().issues, ["c1"])
    names = {c.name for c in sc.reconcile(sc.expected_from(runs(), "wiring"), obs) if not c.ok}
    assert names == {"runs not in the log"}


def test_issue_title_variants_are_summed_per_issue():
    rows = [{"issue": "P-1", "title": "[a/t] blind spend: the run failed and $0.0010 bought nothing", "count()": 2},
            {"issue": "P-1", "title": "[a/t] blind spend: the run failed and $0.0011 bought nothing", "count()": 3}]
    obs = sc.observed_from([], [], rows, [])
    assert obs.issues == [{"issue": "P-1", "title": rows[0]["title"], "events": 5}]


@pytest.mark.parametrize("title,kind", [
    ("[a/t] blind spend: the run failed and $0.0031 bought nothing", "blind"),
    ("[a/t] 2.5x par: $0.0037 over par, mostly retries that bought nothing", "over_par"),
    ("Spend Regression [a/t]: spend per successful run +37% in a@v2", "regression"),
    ("LLMError: upstream provider returned 502", "other"),
])
def test_issue_kinds_follow_the_titles_parline_writes(title, kind):
    assert sc.kind_of(title) == kind


def test_utc_range_carries_a_timezone():
    assert sc._range((0.0, 60.0)) == "1970-01-01T00:00:00Z..1970-01-01T00:01:00Z"


def test_a_regression_issue_must_open_on_the_agent_span_that_fired_it():
    exp = sc.expected_from(runs(), "wiring")
    assert exp.regression_spans == {"t2" * 16: "b" * 16}         # the blind run fired it
    assert sc.link_target(exp, "regression", "t2" * 16) == "b" * 16
    assert sc.link_target(exp, "blind", "t2" * 16) == "blind-top"
    assert sc.link_target(exp, "over_par", "t1" * 16) == "ok-top"
    assert sc.link_target(exp, "regression", "t1" * 16) is None   # that run fired nothing
    assert set(sc.TRACE_LINKS) == {"blind", "over_par", "regression"}
    assert sc.TRACE_LINKS["regression"][1] == frozenset({"gen_ai.invoke_agent"})


ALL = "sum(gen_ai.cost.total_tokens)"
PAID = "sum(tags[parline.cost.paid,number])"


def cost(all_rows, billed_rows):
    return sc.cost_observation(all_rows, billed_rows, sc.expected_from(runs(), "wiring"))


def test_cost_kept_when_sentrys_field_equals_the_bill():
    [row] = cost([{"release": REL, "count()": 5, ALL: 0.0011}],
                 [{"release": REL, "count()": 4, ALL: 0.0009, PAID: 0.0009 + 1e-12}])
    assert row.verdict == "Sentry kept the billed cost"
    assert (row.model_spans, row.billed_spans) == (5, 4)
    assert row.local_cost_actual == pytest.approx(0.005)


def test_cost_replaced_when_sentry_prices_the_call_itself():
    [row] = cost([{"release": REL, "count()": 4, ALL: 0.0024}],
                 [{"release": REL, "count()": 4, ALL: 0.0024, PAID: 0.0008}])
    assert row.verdict == "Sentry replaced the bill with its own estimate (3.00x)"


def test_cost_without_a_bill_is_called_an_estimate():
    [row] = cost([{"release": REL, "count()": 7, ALL: 0.35}], [])
    assert row.verdict.startswith("no billed spans")
    assert (row.billed_spans, row.billed, row.sentry_cost) == (0, None, 0.35)


def test_cost_missing_on_billed_spans_is_named():
    [row] = cost([{"release": REL, "count()": 2, ALL: None}],
                 [{"release": REL, "count()": 2, ALL: None, PAID: 0.0005}])
    assert row.verdict == "Sentry shows no cost on the billed spans"


# ------------------------------------------------------------------ the CLI wrapper
def _fake_sentry(tmp_path, body):
    exe = tmp_path / "sentry"
    exe.write_text("#!/bin/sh\n" + body + "\n")
    exe.chmod(0o755)
    return str(exe)


@pytest.mark.parametrize("body, timeout, says", [
    ("echo 'warning: update available'", 60, "not JSON"),   # exit 0, but no JSON
    ("printf ''", 60, "not JSON"),                           # exit 0, empty output
    ("exec sleep 30", 1, "timed out"),                       # hung
])
def test_every_cli_failure_is_a_cli_error(tmp_path, body, timeout, says):
    """Review finding: only a non-zero exit became CliError. Non-JSON output and a hung CLI
    escaped as JSONDecodeError / TimeoutExpired, and every caller catches CliError only
    (pre-flight lost its whole report to one traceback)."""
    cli = sc.SentryCli(_fake_sentry(tmp_path, body), timeout=timeout)
    with pytest.raises(sc.CliError, match=says):
        cli.json("issue", "list")


def test_a_cli_that_cannot_be_started_is_a_cli_error(tmp_path):
    cli = sc.SentryCli(_fake_sentry(tmp_path, "true"))
    (tmp_path / "sentry").chmod(0o644)                       # present but not executable
    with pytest.raises(sc.CliError, match="could not run"):
        cli.json("issue", "list")
