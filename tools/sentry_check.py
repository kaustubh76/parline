"""Reconcile what Sentry stored with Parline's local run log.

    python tools/sentry_check.py --project acr-rm/parline-wiring --env wiring --log out/wiring/runs.jsonl
    python tools/sentry_check.py --project acr-rm/parline --env challenge --log out/runs.jsonl

Every number in the write-up must trace to a file (spec section 18). This checks that
the numbers Sentry shows (Explore, Issues, traces, Conversations) are the same numbers
Parline wrote to its run log, for the log's own time window:

* runs: agent spans per release and verdict;
* money: per release, sum(tags[parline.cost.actual,number]) and the five
  sum(tags[parline.c.*,number]) shortfall components;
* hidden tool failures: failed outcome while the span status is ok;
* issues: blind-spend and over-par events, one Spend Regression issue per fired release;
* trace links: an issue's contexts.trace.span_id is that run's top_span and resolves to a
  gen_ai.chat span in Sentry;
* conversations: every conversation id in the log is listed.

Sentry ingests asynchronously (a minute or two), so count checks are polled until they
match or ``--wait`` seconds pass. Results go to ``evidence/sentry-check-<env>-<date>.{json,md}``.
Exit status: 0 all checks pass, 1 a mismatch, 2 bad input or the CLI failed.

Uses the authenticated ``sentry`` CLI (``SENTRY_CLI`` env var, else PATH, else
``~/.local/bin/sentry``), which also handles auth: no token is read here.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from parline import conventions as C
from parline.report.statement import load_runs
from parline.types import RunRecord

ROOT = Path(__file__).resolve().parent.parent
MONEY = (C.A_COST_ACTUAL,) + tuple(C.component_attr(c) for c in C.COMPONENTS)
REL_TOL, ABS_TOL = 1e-6, 1e-9
OVER_PAR_ISSUE_RATIO = 2.0                      # ParlineConfig.over_par_issue_ratio default
_OVER_PAR_TITLE = re.compile(r"^\[[^\]]+\] [\d.]+x par: ")


def typed(attr: str) -> str:
    """How Explore must reference a numeric custom attribute (ADR-0001, check 2)."""
    return f"tags[{attr},number]"


# ===================================================================== expectations
@dataclass(frozen=True)
class Expected:
    runs: dict[str, int]                         # "release|verdict" -> count
    money: dict[str, float]                      # "release|attr" -> sum
    hidden_failures: int
    blind_events: int
    over_par_events: int
    regressions: list[str]                       # "agent/task|release"
    conversations: list[str]
    top_spans: dict[str, str]                    # trace_id -> top_span
    window: tuple[float, float]                  # unix seconds, padded


def expected_from(runs: Iterable[RunRecord], env: str) -> Expected:
    """What Sentry must show, computed from the log alone (pure)."""
    mine = [r for r in runs if r.environment == env]
    if not mine:
        raise ValueError(f"no runs with environment {env!r} in the log")
    counts: Counter[str] = Counter(f"{r.release}|{r.verdict}" for r in mine)
    money: dict[str, float] = defaultdict(float)
    for r in mine:
        if r.cost_actual is not None:
            money[f"{r.release}|{C.A_COST_ACTUAL}"] += r.cost_actual
        for comp in C.COMPONENTS if r.components else ():
            money[f"{r.release}|{C.component_attr(comp)}"] += r.components.get(comp, 0.0) or 0.0
    regressions = sorted({f"{r.agent}/{r.task}|{r.release}" for r in mine
                          if r.extra.get("regression_baseline")})
    starts = [r.ts - r.duration_s for r in mine]
    return Expected(
        runs=dict(counts), money=dict(money),
        hidden_failures=sum(int(r.extra.get("hidden_tool_failures", 0)) for r in mine),
        blind_events=sum(1 for r in mine if r.path_verdict == "broken" and r.cost_actual is not None),
        over_par_events=sum(1 for r in mine if r.path_verdict != "broken" and r.par is not None
                            and r.par_provisional is False and r.ratio is not None
                            and r.ratio >= OVER_PAR_ISSUE_RATIO),
        regressions=regressions,
        conversations=sorted({r.conversation_id for r in mine if r.conversation_id}),
        top_spans={r.trace_id: r.top_span for r in mine if r.top_span},
        window=(min(starts) - 300, max(r.ts for r in mine) + 900),
    )


# ======================================================================= observation
@dataclass(frozen=True)
class Observed:
    runs: dict[str, int]
    money: dict[str, float]
    hidden_failures: int
    issues: list[dict[str, Any]]                 # {"issue", "title", "events"} per issue
    conversations: list[str]


def observed_from(agent_rows: Sequence[dict[str, Any]], hidden_rows: Sequence[dict[str, Any]],
                  issue_rows: Sequence[dict[str, Any]], conversation_rows: Sequence[dict[str, Any]]
                  ) -> Observed:
    """Normalise raw CLI JSON rows (pure)."""
    runs: dict[str, int] = {}
    money: dict[str, float] = defaultdict(float)
    for row in agent_rows:
        release, verdict = row.get("release"), row.get(C.A_VERDICT)
        runs[f"{release}|{verdict}"] = runs.get(f"{release}|{verdict}", 0) + int(row["count()"])
        for attr in MONEY:
            value = row.get(f"sum({typed(attr)})")
            if isinstance(value, (int, float)):
                money[f"{release}|{attr}"] += float(value)
    issues: dict[str, dict[str, Any]] = {}
    for row in issue_rows:                       # one row per (issue, title variant)
        entry = issues.setdefault(row["issue"], {"issue": row["issue"], "title": row["title"],
                                                 "events": 0})
        entry["events"] += int(row["count()"])
    return Observed(
        runs=runs, money=dict(money),
        hidden_failures=sum(int(r["count()"]) for r in hidden_rows),
        issues=sorted(issues.values(), key=lambda i: i["issue"]),
        conversations=sorted({str(r["conversationId"]) for r in conversation_rows
                              if r.get("conversationId")}),
    )


# ======================================================================== reconcile
@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    local: Any
    sentry: Any
    note: str = ""


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL)


def kind_of(title: str) -> str:
    if title.startswith("Spend Regression ["):
        return "regression"
    if " blind spend: " in title:
        return "blind"
    if _OVER_PAR_TITLE.match(title):
        return "over_par"
    return "other"


def reconcile(exp: Expected, obs: Observed) -> list[Check]:
    """Every count and sum the log implies, against what Sentry returned (pure)."""
    checks = [Check(f"runs {key.replace('|', ' / ')}", obs.runs.get(key, 0) == n, n,
                    obs.runs.get(key, 0)) for key, n in sorted(exp.runs.items())]
    extra = sorted(set(obs.runs) - set(exp.runs))
    if extra:
        checks.append(Check("runs not in the log", False, 0, {k: obs.runs[k] for k in extra},
                            "Sentry has agent spans the log does not"))
    for key, value in sorted(exp.money.items()):
        got = obs.money.get(key, 0.0)
        checks.append(Check(f"sum {key.replace('|', ' / ')}", _close(value, got),
                            round(value, 9), round(got, 9)))
    checks.append(Check("hidden tool failures", exp.hidden_failures == obs.hidden_failures,
                        exp.hidden_failures, obs.hidden_failures,
                        "failed outcome, span status ok (Sentry counts these as successes)"))
    by_kind: dict[str, int] = defaultdict(int)
    for issue in obs.issues:
        by_kind[kind_of(issue["title"])] += issue["events"]
    checks.append(Check("blind-spend issue events", by_kind["blind"] == exp.blind_events,
                        exp.blind_events, by_kind["blind"]))
    checks.append(Check("over-par issue events", by_kind["over_par"] == exp.over_par_events,
                        exp.over_par_events, by_kind["over_par"]))
    titles = [i["title"] for i in obs.issues if kind_of(i["title"]) == "regression"]
    for reg in exp.regressions:
        key, release = reg.split("|")
        hit = [t for t in titles if t.startswith(f"Spend Regression [{key}]")
               and t.endswith(f" in {release}")]
        checks.append(Check(f"Spend Regression issue {key} in {release}", len(hit) == 1, 1,
                            len(hit)))
    if len(titles) != len(exp.regressions):
        checks.append(Check("Spend Regression issues in total", False, len(exp.regressions),
                            len(titles)))
    missing = sorted(set(exp.conversations) - set(obs.conversations))
    checks.append(Check("conversations listed", not missing, len(exp.conversations),
                        len(exp.conversations) - len(missing),
                        f"missing: {', '.join(missing[:5])}" if missing else ""))
    return checks


# ============================================================================= CLI
class CliError(RuntimeError):
    pass


class SentryCli:
    def __init__(self, exe: str | None = None) -> None:
        self.exe = exe or os.environ.get("SENTRY_CLI") or shutil.which("sentry") \
            or str(Path.home() / ".local" / "bin" / "sentry")
        if not Path(self.exe).exists() and not shutil.which(self.exe):
            raise CliError(f"sentry CLI not found ({self.exe}); install it or set SENTRY_CLI")

    def json(self, *args: str) -> Any:
        """A CLI command's ``--json`` output."""
        return self._run(*args, "--json")

    def api(self, path: str, method: str = "GET", data: dict[str, Any] | None = None) -> Any:
        """A raw REST response (``sentry api`` prints the body as is; no ``--json``)."""
        extra: list[str] = ["--method", method] if method != "GET" else []
        if data is not None:
            extra += ["--data", json.dumps(data)]
        return self._run("api", path, *extra)

    def _run(self, *args: str) -> Any:
        proc = subprocess.run([self.exe, *args], capture_output=True, text=True,
                              timeout=120, check=False)
        if proc.returncode != 0:
            raise CliError(f"sentry {' '.join(args[:2])} exited {proc.returncode}: "
                           f"{proc.stderr.strip()[:500]}")
        return json.loads(proc.stdout)


def _range(window: tuple[float, float]) -> str:
    """Absolute UTC range. The suffix matters: without it the CLI reads local time."""
    def fmt(t: float) -> str:
        return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{fmt(window[0])}..{fmt(window[1])}"


def observe(cli: SentryCli, project: str, env: str, window: tuple[float, float]) -> Observed:
    span_args = ("explore", project, "--dataset", "spans", "-e", env, "-t", _range(window),
                 "--fresh", "-n", "1000")
    queries = {
        "agent": (*span_args, "-F", "release", "-F", C.A_VERDICT, "-F", "count()",
                  *[a for attr in MONEY for a in ("-F", f"sum({typed(attr)})")],
                  "-q", f"span.op:{C.OP_AGENT}"),
        "hidden": (*span_args, "-F", "count()",
                   "-q", f"span.op:{C.OP_TOOL} !{C.T_OUTCOME}:ok span.status:ok"),
        "issues": ("explore", project, "--dataset", "errors", "-e", env, "-t", _range(window),
                   "--fresh", "-n", "1000", "-F", "issue", "-F", "title", "-F", "count()",
                   "-q", f"logger:{C.ISSUE_LOGGER}"),
        "conversations": ("agent-conversation", "list", project, "-t", _range(window),
                          "-n", "1000", "--fields", "conversationId"),
    }
    with ThreadPoolExecutor(max_workers=len(queries)) as pool:   # independent network calls
        futures = {name: pool.submit(cli.json, *args) for name, args in queries.items()}
        got = {name: f.result() for name, f in futures.items()}
    convs = got["conversations"]
    rows = convs.get("data", convs) if isinstance(convs, dict) else convs
    return observed_from(got["agent"]["data"], got["hidden"]["data"], got["issues"]["data"], rows)


def _trace_link(cli: SentryCli, project: str, exp: Expected, kind: str, issue: dict[str, Any],
                attempts: int) -> Check:
    org = project.split("/")[0]
    trace = cli.json("issue", "view", f"{org}/{issue['issue']}", "--fields",
                     "event.contexts.trace")["event"]["contexts"]["trace"]
    trace_id, span_id = trace.get("trace_id", ""), trace.get("span_id", "")
    local_top = exp.top_spans.get(trace_id)
    op = None
    for attempt in range(attempts):            # a fresh span may not be queryable yet
        try:
            spans = cli.json("span", "view", f"{project}/{trace_id}", span_id,
                             "--fields", "span_id,op")
            op = (spans[0] if isinstance(spans, list) else spans).get("op")
            break
        except CliError:
            time.sleep(5 * (attempt + 1))
    return Check(f"{kind} issue {issue['issue']} opens on the run's top span",
                 local_top == span_id and op in C.OP_CHAT,
                 f"top_span {local_top}", f"span {span_id} ({op or 'not found'})",
                 f"trace {trace_id}")


def trace_link_checks(cli: SentryCli, project: str, exp: Expected, obs: Observed,
                      attempts: int = 6) -> list[Check]:
    """For one issue of each run-level kind: the event's span is that run's top_span and
    exists in Sentry as a model span. The kinds are independent: checked concurrently."""
    picks = [(kind, issue) for kind in ("blind", "over_par")
             for issue in [next((i for i in obs.issues if kind_of(i["title"]) == kind), None)]
             if issue is not None]
    with ThreadPoolExecutor(max_workers=max(1, len(picks))) as pool:
        return list(pool.map(lambda p: _trace_link(cli, project, exp, p[0], p[1], attempts),
                             picks))


# ============================================================================ main
def run(args: argparse.Namespace) -> int:
    try:
        exp = expected_from(load_runs(args.log), args.env)
        cli = SentryCli()
    except (OSError, ValueError, CliError) as exc:
        print(f"sentry_check: {exc}", file=sys.stderr)
        return 2
    deadline = time.monotonic() + args.wait
    delay = 5.0
    while True:
        try:
            obs = observe(cli, args.project, args.env, exp.window)
        except CliError as exc:
            print(f"sentry_check: {exc}", file=sys.stderr)
            return 2
        checks = reconcile(exp, obs)
        failing = [c for c in checks if not c.ok]
        if not failing or time.monotonic() + delay > deadline:
            break
        print(f"  {len(failing)} checks not matching yet (ingestion lag?); retrying in "
              f"{delay:.0f}s", file=sys.stderr)
        time.sleep(delay)
        delay = min(delay * 1.5, 30.0)
    checks += trace_link_checks(cli, args.project, exp, obs)
    write_evidence(args, exp, obs, checks)
    passed = sum(c.ok for c in checks)
    for c in checks:
        print(f"  {'ok  ' if c.ok else 'FAIL'}  {c.name}: local {c.local}, sentry {c.sentry}"
              + (f"  ({c.note})" if c.note else ""))
    print(f"{passed}/{len(checks)} checks pass for {args.project} environment {args.env}")
    return 0 if passed == len(checks) else 1


def write_evidence(args: argparse.Namespace, exp: Expected, obs: Observed,
                   checks: list[Check]) -> None:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"sentry-check-{args.env}-{dt.date.today().isoformat()}"
    meta = {"project": args.project, "environment": args.env, "log": args.log,
            "window_utc": _range(exp.window),
            "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    stem.with_suffix(".json").write_text(json.dumps(
        {**meta, "checks": [asdict(c) for c in checks], "issues": obs.issues}, indent=1,
        default=str), encoding="utf-8")
    lines = [f"# Sentry reconciliation: {args.project}, environment `{args.env}`", "",
             f"Run log `{args.log}`, window {meta['window_utc']}, checked {meta['checked_at']}.",
             "", "| Check | Local log | Sentry | Result |", "|---|---|---|---|"]
    lines += [f"| {c.name} | {c.local} | {c.sentry} | {'pass' if c.ok else '**FAIL**'}"
              f"{' (' + c.note + ')' if c.note else ''} |" for c in checks]
    lines += ["", "Issues in the window:", ""]
    lines += [f"- {i['issue']}: {i['events']} events, {i['title']}" for i in obs.issues]
    stem.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"evidence: {stem.with_suffix('.md').relative_to(ROOT) if stem.is_relative_to(ROOT) else stem}")


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--project", required=True, help="org/project, e.g. acr-rm/parline")
    p.add_argument("--env", required=True, help="Sentry environment of the runs")
    p.add_argument("--log", default="out/runs.jsonl", help="Parline run log (JSONL)")
    p.add_argument("--wait", type=float, default=180.0, help="seconds to wait for ingestion")
    p.add_argument("--out", default=str(ROOT / "evidence"), help="evidence directory")
    return run(p.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
