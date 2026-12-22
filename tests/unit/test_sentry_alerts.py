"""tools/sentry_alerts.py: rule definitions and the status summary (no CLI, no network)."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
_tools = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(_tools))                       # sentry_alerts imports sentry_check
_spec = importlib.util.spec_from_file_location("sentry_alerts", _tools / "sentry_alerts.py")
sa = importlib.util.module_from_spec(_spec)
sys.modules["sentry_alerts"] = sa
_spec.loader.exec_module(sa)


def by_name(env="challenge"):
    return {r["name"]: r for r in sa.rules(env)}


def test_regression_alert_fires_on_new_regression_issues_in_the_environment():
    r = by_name()["Parline: Spend Regression"]
    assert r["condition"] == "first-seen"
    keys = {(f["comparison"]["key"], f["comparison"]["value"]) for f in r["filters"]}
    assert keys == {("parline.kind", "spend_regression"), ("environment", "challenge")}


def test_burst_alert_has_no_trigger_so_its_frequency_filter_sees_every_event():
    r = by_name("pilot")["Parline: blind spend burst"]
    assert r["condition"] is None
    freq = [f for f in r["filters"] if f["type"] == "event_frequency_count"]
    assert freq == [{"type": "event_frequency_count",
                     "comparison": {"value": 10, "interval": "1h"}, "conditionResult": True}]
    tags = {f["comparison"]["key"]: f["comparison"]["value"]
            for f in r["filters"] if f["type"] == "tagged_event"}
    assert tags == {"parline.verdict": "blind", "environment": "pilot"}


def test_create_args_carry_action_filters_and_dry_run():
    rule = by_name()["Parline: blind spend burst"]
    args = sa.create_args("o/p", rule, sa.email_user("42"), dry_run=True)
    assert "--condition" not in args and args[-1] == "--dry-run"
    action = json.loads(args[args.index("--action") + 1])
    assert action["config"] == {"targetType": "user", "targetIdentifier": "42"}
    assert args.count("--filter") == 3 and args[args.index("--filter-match") + 1] == "all"
    regression = sa.create_args("o/p", by_name()["Parline: Spend Regression"], sa.EMAIL_OWNERS,
                                dry_run=False)
    assert regression[regression.index("--condition") + 1] == "first-seen"
    assert "--dry-run" not in regression


STORED = {
    "id": "6548475", "name": "Parline: blind spend burst", "enabled": True,
    "config": {"frequency": 60}, "lastTriggered": None,
    "triggers": {"logicType": "any-short", "conditions": [], "actions": []},
    "actionFilters": [{"logicType": "all", "conditions": [
        {"type": "tagged_event", "comparison": {"key": "parline.verdict", "match": "eq",
                                                "value": "blind"}},
        {"type": "event_frequency_count", "comparison": {"value": 10, "interval": "1h"}}],
        "actions": [{"type": "email", "data": {"fallthroughType": "ActiveMembers"},
                     "config": {"targetType": "issue_owners", "targetIdentifier": None}}]}],
}


def test_summary_states_when_if_then_and_last_fired():
    s = sa.summarize(STORED)
    assert s["when"] == ["every event (no trigger)"]
    assert s["if"] == ["parline.verdict eq blind", "events > 10 in 1h"]
    assert s["then"] == ["email→issue_owners"]
    assert (s["enabled"], s["frequency_min"], s["last_triggered"]) == (True, 60, None)


def test_summary_names_triggers_and_user_targets():
    stored = {**STORED, "triggers": {"conditions": [{"type": "first_seen_event"}]},
              "lastTriggered": "2026-12-22T06:00:00Z",
              "actionFilters": [{"conditions": [], "actions": [sa.email_user("7")]}]}
    s = sa.summarize(stored)
    assert s["when"] == ["first_seen_event"]
    assert s["then"] == ["email→user:7"] and s["if"] == []
    assert s["last_triggered"] == "2026-12-22T06:00:00Z"
