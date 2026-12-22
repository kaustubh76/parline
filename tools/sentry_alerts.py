"""Parline's two issue alerts (spec section 13), as code.

    python tools/sentry_alerts.py --project acr-rm/parline --env challenge [--dry-run]
    python tools/sentry_alerts.py --project acr-rm/parline --status
    python tools/sentry_alerts.py --project acr-rm/parline-wiring --env wiring --to-me

* "Parline: Spend Regression": a new issue tagged ``parline.kind:spend_regression``.
* "Parline: blind spend burst": a blind-spend issue (``parline.verdict:blind``) with more
  than 10 events in an hour, at most one email an hour. It has no trigger on purpose: an
  issue alert without one checks its filters on every event, which is what a frequency
  filter needs (a first-seen trigger would see each issue exactly once, at one event).

Both email the issue owners, falling back to active members (as Sentry's default rule does).
``--to-me`` emails only the signed-in user instead: for test rules in a test project, so
nobody else in the organisation is paged by synthetic data.

Environment scoping is an event-tag filter (``environment eq <env>``), not the rule's
environment setting: Sentry creates an environment only when its first event arrives, and
the alerts should exist before the first real run. The filter also keeps test traffic in
other environments from ever paging anyone.

Idempotent: a rule whose name already exists is reported and left unchanged.
``--status`` prints each rule's trigger, filters, state and when it last fired: evidence
that an alert is configured as intended and whether real data triggered it.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from sentry_check import CliError, SentryCli

from parline import conventions as C

EMAIL_OWNERS: dict[str, Any] = {
    "type": "email", "data": {"fallthroughType": "ActiveMembers"},
    "config": {"targetType": "issue_owners", "targetIdentifier": None}}


def email_user(user_id: str) -> dict[str, Any]:
    return {"type": "email", "data": {}, "config": {"targetType": "user",
                                                     "targetIdentifier": str(user_id)}}


def tag_is(key: str, value: str) -> dict[str, Any]:
    return {"type": "tagged_event", "comparison": {"key": key, "match": "eq", "value": value},
            "conditionResult": True}


def rules(env: str) -> list[dict[str, Any]]:
    in_env = tag_is("environment", env)
    return [
        {"name": "Parline: Spend Regression", "condition": "first-seen", "frequency": 30,
         "filters": [tag_is(C.TAG_KIND, C.KIND_SPEND_REGRESSION), in_env]},
        {"name": "Parline: blind spend burst", "condition": None, "frequency": 60,
         "filters": [tag_is(C.TAG_VERDICT, "blind"), in_env,
                     {"type": "event_frequency_count",
                      "comparison": {"value": 10, "interval": "1h"}, "conditionResult": True}]},
    ]


def create_args(project: str, rule: dict[str, Any], action: dict[str, Any],
                dry_run: bool) -> list[str]:
    args = ["alert", "issues", "create", project, "--name", rule["name"],
            "--action", json.dumps(action), "--filter-match", "all",
            "--frequency", str(rule["frequency"]), "--fields", "id,name,status,dryRun"]
    if rule["condition"]:
        args += ["--condition", rule["condition"]]
    for f in rule["filters"]:
        args += ["--filter", json.dumps(f)]
    if dry_run:
        args.append("--dry-run")
    return args


def _listing(cli: SentryCli, project: str) -> list[dict[str, Any]]:
    listing = cli.json("alert", "issues", "list", project)
    rows = listing.get("data", listing) if isinstance(listing, dict) else listing
    return [r for r in rows if isinstance(r, dict)]


def ensure(cli: SentryCli, project: str, env: str, dry_run: bool, to_me: bool = False) -> int:
    existing = {r["name"]: r for r in _listing(cli, project)}
    action = email_user(my_user_id(cli)) if to_me else EMAIL_OWNERS
    for rule in rules(env):
        if rule["name"] in existing:
            print(f"exists, left unchanged: {rule['name']} (id {existing[rule['name']]['id']})")
            continue
        made = cli.json(*create_args(project, rule, action, dry_run))
        state = "would create" if made.get("dryRun") else f"created (id {made.get('id')})"
        print(f"{state}: {rule['name']}")
    return 0


def my_user_id(cli: SentryCli) -> str:
    """The signed-in user's id, and nothing else from the profile."""
    me = cli.api("/api/0/users/me/")
    uid = me.get("id") if isinstance(me, dict) else None
    if not uid:
        raise CliError("could not read the signed-in user's id")
    return str(uid)


# ------------------------------------------------------------------ status
def _cond(c: dict[str, Any]) -> str:
    comp = c.get("comparison")
    if c.get("type") == "tagged_event" and isinstance(comp, dict):
        return f"{comp.get('key')} {comp.get('match')} {comp.get('value')}"
    if c.get("type") == "event_frequency_count" and isinstance(comp, dict):
        return f"events > {comp.get('value')} in {comp.get('interval')}"
    return str(c.get("type"))


def summarize(rule: dict[str, Any]) -> dict[str, Any]:
    """One rule as the facts that decide when it fires and whom it tells."""
    trig = [str(c.get("type")) for c in (rule.get("triggers") or {}).get("conditions") or []]
    filters: list[str] = []
    actions: list[str] = []
    for group in rule.get("actionFilters") or []:
        filters += [_cond(c) for c in group.get("conditions") or []]
        for a in group.get("actions") or []:
            cfg = a.get("config") or {}
            target = cfg.get("targetType")
            if cfg.get("targetIdentifier"):
                target = f"{target}:{cfg['targetIdentifier']}"
            actions.append(f"{a.get('type')}→{target}")
    return {"id": str(rule.get("id")), "name": rule.get("name"),
            "enabled": bool(rule.get("enabled")),
            "when": trig or ["every event (no trigger)"], "if": filters, "then": actions,
            "frequency_min": (rule.get("config") or {}).get("frequency"),
            "last_triggered": rule.get("lastTriggered")}


def status(cli: SentryCli, project: str, as_json: bool) -> int:
    rows = [summarize(r) for r in _listing(cli, project)]
    if as_json:
        print(json.dumps(rows, indent=1))
        return 0
    for s in rows:
        print(f"{s['name']} (id {s['id']}, {'enabled' if s['enabled'] else 'DISABLED'}, "
              f"at most every {s['frequency_min']} min)")
        print(f"  when: {', '.join(s['when'])}")
        print(f"  if:   {'; '.join(s['if']) or '-'}")
        print(f"  then: {', '.join(s['then']) or '-'}")
        print(f"  last fired: {s['last_triggered'] or 'never'}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--project", required=True, help="org/project, e.g. acr-rm/parline")
    p.add_argument("--env", default="challenge", help="environment whose events may alert")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--to-me", action="store_true",
                   help="email only the signed-in user (test rules in a test project)")
    p.add_argument("--status", action="store_true", help="show the rules; change nothing")
    p.add_argument("--json", action="store_true", help="with --status: JSON output")
    args = p.parse_args(argv)
    try:
        cli = SentryCli()
        if args.status:
            return status(cli, args.project, args.json)
        return ensure(cli, args.project, args.env, args.dry_run, args.to_me)
    except CliError as exc:
        print(f"sentry_alerts: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
