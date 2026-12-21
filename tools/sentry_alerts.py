"""Parline's two issue alerts (spec section 13), as code.

    python tools/sentry_alerts.py --project acr-rm/parline --env challenge [--dry-run]

* "Parline: Spend Regression": a new issue tagged ``parline.kind:spend_regression``.
* "Parline: blind spend burst": a blind-spend issue (``parline.verdict:blind``) with more
  than 10 events in an hour, at most one email an hour.

Both email the issue owners, falling back to active members (as Sentry's default rule does).

Environment scoping is an event-tag filter (``environment eq <env>``), not the rule's
environment setting: Sentry creates an environment only when its first event arrives, and
the alerts should exist before the first real run. The filter also keeps test traffic in
other environments from ever paging anyone.

Idempotent: a rule whose name already exists is reported and left unchanged.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from sentry_check import CliError, SentryCli

from parline import conventions as C

EMAIL_OWNERS = {"type": "email", "data": {"fallthroughType": "ActiveMembers"},
                "config": {"targetType": "issue_owners", "targetIdentifier": None}}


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


def ensure(cli: SentryCli, project: str, env: str, dry_run: bool) -> int:
    listing = cli.json("alert", "issues", "list", project)
    existing = {r["name"]: r for r in (listing.get("data", listing) if isinstance(listing, dict)
                                       else listing)}
    for rule in rules(env):
        if rule["name"] in existing:
            print(f"exists, left unchanged: {rule['name']} (id {existing[rule['name']]['id']})")
            continue
        args = ["alert", "issues", "create", project, "--name", rule["name"],
                "--action", json.dumps(EMAIL_OWNERS), "--filter-match", "all",
                "--frequency", str(rule["frequency"]), "--fields", "id,name,status,dryRun"]
        if rule["condition"]:
            args += ["--condition", rule["condition"]]
        for f in rule["filters"]:
            args += ["--filter", json.dumps(f)]
        if dry_run:
            args.append("--dry-run")
        made = cli.json(*args)
        state = "would create" if made.get("dryRun") else f"created (id {made.get('id')})"
        print(f"{state}: {rule['name']}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--project", required=True, help="org/project, e.g. acr-rm/parline")
    p.add_argument("--env", default="challenge", help="environment whose events may alert")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    try:
        return ensure(SentryCli(), args.project, args.env, args.dry_run)
    except CliError as exc:
        print(f"sentry_alerts: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
