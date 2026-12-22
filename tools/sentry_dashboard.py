"""The Parline dashboard (spec section 13) as code.

    python tools/sentry_dashboard.py validate --project acr-rm/parline-wiring --env wiring
    python tools/sentry_dashboard.py create   --project acr-rm/parline-wiring --title-suffix " (wiring)" --environment wiring
    python tools/sentry_dashboard.py create   --project acr-rm/parline --environment challenge

``validate`` runs every widget's exact query through Explore and prints how many rows
it returns, so a typo or an untyped numeric field fails here and not on a blank widget.
``create`` is idempotent: if a dashboard with the title exists its widgets are left alone
(no widget edits, no deletes). Numeric ``parline.*`` fields use the typed form
``tags[<name>,number]``, the only form Sentry aggregates (ADR-0001, platform check 2).

``--environment`` saves the dashboard's environment filter, on a new or an existing
dashboard, so the post's numbers come from one environment only: the main project also
holds the spike (``spike``) and the pilot (``pilot``), whose releases would otherwise appear
as extra series in every "by release" widget. It is a partial update of that one field;
the dashboard's revisions (``sentry dashboard revisions``) are the way back.

Layout (6-column grid): three KPIs; spend vs par and over-par by cause; verdicts and
efficiency by release; blind spend by task; hidden tool failures.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sentry_check import CliError, SentryCli

from parline import conventions as C

AGENTS = f"span.op:{C.OP_AGENT}"
TOOLS_HIDDEN = f"span.op:{C.OP_TOOL} !{C.T_OUTCOME}:ok span.status:ok"
TITLE = "Parline: agent spend quality"


def num(attr: str) -> str:
    return f"tags[{attr},number]"


def comp(name: str) -> str:
    return f"sum({num(C.component_attr(name))})"


@dataclass(frozen=True)
class Widget:
    title: str
    display: str
    queries: tuple[str, ...]
    where: str = AGENTS
    group_by: tuple[str, ...] = ()
    sort: str | None = None
    limit: int | None = None
    width: int = 3
    height: int = 2


WIDGETS: tuple[Widget, ...] = (
    Widget("Efficiency (par ÷ actual)", "big_number", (f"avg({num(C.A_EFFICIENCY)})",),
           width=2, height=1),
    Widget("Agent spend (actual)", "big_number", (f"sum({num(C.A_COST_ACTUAL)})",),
           width=2, height=1),
    Widget("Blind spend (failed runs)", "big_number", (comp("failure"),), width=2, height=1),
    Widget("Spend per run vs par, by release", "line",
           (f"avg({num(C.A_COST_ACTUAL)})", f"avg({num(C.A_PAR)})"), group_by=("release",),
           limit=5),
    Widget("Over par by cause", "bar", tuple(comp(c) for c in C.COMPONENTS)),
    Widget("Run verdicts", "bar", ("count()",), group_by=(C.A_VERDICT,), limit=6),
    Widget("Efficiency by release", "bar", (f"avg({num(C.A_EFFICIENCY)})",),
           group_by=("release",), limit=5),
    Widget("Blind spend by task and release", "table", (comp("failure"), "count()"),
           where=f"{AGENTS} {C.A_VERDICT}:blind", group_by=(C.A_TASK, "release"),
           sort=f"-{comp('failure')}", limit=20, width=6),
    Widget("Hidden tool failures (failed outcome, span status ok)", "table", ("count()",),
           where=TOOLS_HIDDEN, group_by=(C.IN_TOOL_NAME, C.T_OUTCOME), sort="-count()",
           limit=20, width=6),
)


def _explore(cli: SentryCli, project: str, env: str | None, period: str,
             w: Widget) -> list[dict[str, object]] | CliError:
    args = ["explore", project, "--dataset", "spans", "-t", period, "--fresh", "-n", "50",
            "-q", w.where]
    if env:
        args += ["-e", env]
    for field in (*w.group_by, *w.queries):
        args += ["-F", field]
    try:
        rows: list[dict[str, object]] = cli.json(*args)["data"]
        return rows
    except CliError as exc:
        return exc


def validate(cli: SentryCli, project: str, env: str | None, period: str) -> int:
    """Run every widget query (concurrently: they are independent network calls)."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda w: _explore(cli, project, env, period, w), WIDGETS))
    bad = 0
    for w, rows in zip(WIDGETS, results, strict=True):
        if isinstance(rows, CliError):
            bad += 1
            print(f"  FAIL  {w.title}: {rows}")
        else:
            print(f"  ok    {w.title}: {len(rows)} row(s)"
                  + (f", e.g. {rows[0]}" if rows and len(str(rows[0])) < 160 else ""))
    return bad


def find(cli: SentryCli, project: str, title: str) -> dict[str, object] | None:
    listing = cli.json("dashboard", "list", project, title)
    rows = listing.get("data", listing) if isinstance(listing, dict) else listing
    return next((d for d in rows if d.get("title") == title), None)


def create(cli: SentryCli, project: str, title: str, environment: str | None = None) -> int:
    existing = find(cli, project, title)
    if existing:
        dash_id = str(existing.get("id"))
        print(f"exists, widgets left unchanged: {title} (id {dash_id})")
        if environment:
            scope_environment(cli, project, dash_id, environment)
        problems = verify(cli, project, dash_id, environment)
        print("  verified" if not problems else f"  VERIFY FAILED: {'; '.join(problems)}")
        return 1 if problems else 0
    made = cli.json("dashboard", "create", project, title, "--fields", "id,url")
    dash_id = str(made["id"])
    for w in WIDGETS:
        args = ["dashboard", "widget", "add", project, dash_id, w.title, "--display", w.display,
                "--dataset", "spans", "--where", w.where, "--width", str(w.width),
                "--height", str(w.height), "--layout", "dense"]
        for q in w.queries:
            args += ["--query", q]
        for g in w.group_by:
            args += ["--group-by", g]
        if w.sort:
            args += ["--sort", w.sort]
        if w.limit:
            args += ["--limit", str(w.limit)]
        cli.json(*args, "--fields", "url")
        print(f"  added {w.display:<10} {w.title}")
    if environment:
        scope_environment(cli, project, dash_id, environment)
    problems = verify(cli, project, dash_id, environment)
    print(f"created: {title} → {made.get('url')}"
          + ("" if not problems else f"\n  VERIFY FAILED: {'; '.join(problems)}"))
    return 1 if problems else 0


def _url(project: str, dash_id: str) -> str:
    return f"/api/0/organizations/{project.split('/')[0]}/dashboards/{dash_id}/"


def scope_environment(cli: SentryCli, project: str, dash_id: str, environment: str) -> None:
    """Save the dashboard's environment filter: a partial update of that field only."""
    stored = cli.api(_url(project, dash_id))
    if stored.get("environment") == [environment]:
        print(f"  environment already {environment}")
        return
    cli.api(_url(project, dash_id), method="PUT", data={"environment": [environment]})
    print(f"  environment {stored.get('environment') or 'all'} → {environment}")


def problems_in(stored: dict[str, object], project_id: int,
                environment: str | None) -> list[str]:
    """What is wrong with a stored dashboard: scope, environment, widget count."""
    problems = []
    if stored.get("projects") != [project_id]:
        problems.append(f"projects {stored.get('projects')} != [{project_id}]")
    if environment is not None and stored.get("environment") != [environment]:
        problems.append(f"environment {stored.get('environment')} != [{environment!r}]")
    widgets = stored.get("widgets")
    n = len(widgets) if isinstance(widgets, list) else 0
    if n != len(WIDGETS):
        problems.append(f"{n} widgets, expected {len(WIDGETS)}")
    return problems


def verify(cli: SentryCli, project: str, dash_id: str,
           environment: str | None = None) -> list[str]:
    """Read the stored dashboard back through the API.

    (``sentry dashboard view --fields projects`` prints None even when the filter is set, so
    the raw API is the source of truth here.)"""
    project_id = int(cli.json("project", "view", project, "--fields", "id")[0]["id"])
    return problems_in(cli.api(_url(project, dash_id)), project_id, environment)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate")
    v.add_argument("--project", required=True)
    v.add_argument("--env")
    v.add_argument("--period", default="7d")
    c = sub.add_parser("create")
    c.add_argument("--project", required=True)
    c.add_argument("--title-suffix", default="")
    c.add_argument("--environment", help="save this environment as the dashboard's filter")
    args = p.parse_args(argv)
    try:
        cli = SentryCli()
        if args.cmd == "validate":
            bad = validate(cli, args.project, args.env, args.period)
            print(f"{len(WIDGETS) - bad}/{len(WIDGETS)} widget queries valid")
            return 1 if bad else 0
        return create(cli, args.project, TITLE + args.title_suffix, args.environment)
    except CliError as exc:
        print(f"sentry_dashboard: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
