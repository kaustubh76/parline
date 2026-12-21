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
