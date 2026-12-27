"""Post numbers and story check: every number the post needs, with the file it comes from.

    python tools/post_numbers.py --evidence evidence/collection-<date>          # the post
    python tools/post_numbers.py --evidence out/pilot-2 --env pilot --preview   # story check

Reads ``<dir>/runs.jsonl`` and, when present, ``statement.txt`` and ``regressions.json`` in the
same folder and the ``tools/sentry_check.py`` evidence whose window covers the log. Writes
``<dir>/post-numbers.md`` (or ``--out``) with four sections:

1. Guards (spec 14 and 18). The log holds one environment, the one the post may quote
   (``challenge``); runs per release; one price date, the bundled snapshot's (14.1); runs that
   hit a GitHub rate limit or timeout (14.6: kept, labelled); ``statement.txt`` still matches
   the log; the Sentry reconciliation passed.
2. Story. Which title the data supports, by the criteria in docs/post/draft.md's author
   notes, with the counts behind each verdict, and which spec 15.3 fallbacks apply.
3. Placeholders. The value of every data placeholder in docs/post/draft.md with its source;
   the ones only a person can fill are listed as "by hand".
4. Leads for "What went wrong": the most expensive broken runs, ready to open in Sentry.

Every number comes from Parline's own report code (``parline.report.statement``), so it
agrees with statement.txt by construction, and the guard checks that it still does.
``--preview`` allows another environment (the pilot) and marks every section "never quote".
Exit 1 on any FAIL.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import _repo_root  # noqa: F401  (puts the repo root on sys.path for Repo Scout)

from agents.repo_scout.run import load_dotenv
from parline.config import FeedConfig
from parline.detect.issues import money, pct
from parline.pricing.feed import PriceFeed
from parline.report.statement import (
    Change,
    NoData,
    Summary,
    compare,
    cost_of,
    load_runs,
    render,
    summarize,
)
from parline.types import RunRecord

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "evidence"
POST_ENV = "challenge"                      # the only environment the post may quote
NO_PROJECT = "<org>/parline"                # shown when no Sentry project is configured

# A README shortcut is the agent's own choice: it read the README (ok) and answered without
# the release evidence. A refused call (get_readme:ratelimit) is GitHub's doing, not a shortcut.
SHORTCUT = re.compile(r"(?:^|[ >(|])get_readme:ok")
INFRA = re.compile(r":(?:ratelimit|timeout)")
DIRECT_OK = "get_latest_release:ok"         # v1 guessed owner/repo and it worked
GUESS = "get_latest_release:"
_VERSION = re.compile(r"@v(\d+)$")
_STATEMENT_HEAD = re.compile(r"^PARLINE STATEMENT  (\S+)  (\S+) → (\S+)  ")

TITLES = {
    "A": "My agent's v2 looked cheaper. Sentry, with Parline, showed each success cost more.",
    "B": "My agent's fix made every answer cost {x} more. Sentry showed me where the money went.",
    "C": "What should this agent run have cost? Par and shortfall for Sentry Agent Tracing",
}
BY_HAND = [
    ("⟦screenshot 1⟧ … ⟦screenshot 8⟧", "docs/post/screenshots.md says where and what"),
    ("⟦link; must play when logged out⟧", "the video link"),
    ("⟦one paragraph: the real failure …⟧", "write it from the leads below"),
    ("⟦team handles, if any⟧", "team handles"),
    ("⟦make test: the count it prints⟧", "run make test on the published commit"),
]


@dataclass(frozen=True)
class Guard:
    status: str                             # PASS, WARN or FAIL
    check: str
    detail: str


@dataclass(frozen=True)
class Variant:
    key: str
    supported: bool
    title: str
    why: list[str]


@dataclass(frozen=True)
class Value:
    placeholder: str
    value: str
    source: str


@dataclass(frozen=True)
class Row:
    """One placeholder that takes a value per release (the post's table)."""
    placeholder: str
    values: dict[str, str]                  # short release label → value
    source: str


@dataclass
class Sheet:
    source: str
    environment: str
    preview: bool
    releases: list[str]
    guards: list[Guard]
    story: list[Variant]
    fallbacks: list[str]
    rows: list[Row]
    values: list[Value]
    leads: list[dict[str, Any]]
    issues: list[dict[str, Any]] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(g.status == "FAIL" for g in self.guards)

    @property
    def recommended(self) -> Variant:
        return next(v for v in self.story if v.supported)      # C always is


# ============================================================================ helpers
def releases_of(runs: Sequence[RunRecord]) -> list[str]:
    """Releases in version order (``@v2`` before ``@v10``); unversioned names last."""
    def key(rel: str) -> tuple[int, int, str]:
        m = _VERSION.search(rel)
        return (0, int(m.group(1)), rel) if m else (1, 0, rel)
    return sorted({str(r.release) for r in runs if r.release}, key=key)


def short(release: str) -> str:
    m = _VERSION.search(release)
    return f"v{m.group(1)}" if m else release


def first_step(r: RunRecord) -> str:
    return (r.signature or "").split(" > ", 1)[0]


def shortcuts(runs: Sequence[RunRecord]) -> list[RunRecord]:
    return [r for r in runs if "ungrounded_answer" in r.motifs and SHORTCUT.search(r.signature or "")]


def infra_hit(runs: Sequence[RunRecord]) -> list[RunRecord]:
    return [r for r in runs if INFRA.search(r.signature or "")]


def _utc(text: str) -> float:
    return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=dt.timezone.utc).timestamp()


def find_sentry_check(env: str, runs: Sequence[RunRecord],
                      directory: Path = EVIDENCE) -> Path | None:
    """The newest ``sentry-check-<env>-*.json`` whose window covers every run in the log."""
    start = min(r.ts - r.duration_s for r in runs)
    end = max(r.ts for r in runs)
    for path in sorted(directory.glob(f"sentry-check-{env}-*.json"), reverse=True):
        try:
            lo, hi = json.loads(path.read_text(encoding="utf-8"))["window_utc"].split("..")
            if _utc(lo) <= start and end <= _utc(hi):
                return path
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def fired_regressions(regressions: Mapping[str, Any] | None,
                      sentry: Mapping[str, Any] | None) -> list[str]:
    fired: list[str] = []
    for entry in ((regressions or {}).get("keys") or {}).values():
        if isinstance(entry, Mapping):
            fired += [str(x) for x in entry.get("fired") or []]
    for issue in (sentry or {}).get("issues") or []:
        title = str(issue.get("title") or "")
        if title.startswith("Spend Regression ["):
            fired.append(title)
    return fired


def project_from(environ: Mapping[str, str]) -> str:
    """The Sentry project, by the same rule as tools/preflight.py: SENTRY_PROJECT, else
    <SENTRY_ORG>/parline."""
    if environ.get("SENTRY_PROJECT"):
        return environ["SENTRY_PROJECT"]
    if environ.get("SENTRY_ORG"):
        return f"{environ['SENTRY_ORG']}/parline"
    return NO_PROJECT


def count_tests() -> int | None:
    try:
        out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q",
                              "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True,
                             text=True, timeout=300, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"(\d+) tests? collected", out)
    return int(m.group(1)) if m else None


def _sps(s: Summary) -> str:
    return money(s.per_success) if s.per_success is not None else "∞ (no success)"


def _biggest(s: Summary) -> str:
    comp, value = max(s.per_run.items(), key=lambda kv: (kv[1], kv[0]))
    return f"{comp} {money(value)}/run" if value > 0 else "none"


# ============================================================================= guards
def guards(runs: Sequence[RunRecord], by_rel: Mapping[str, list[RunRecord]], env: str,
           preview: bool, snapshot_asof: str, agent: str, statement: str | None,
           sentry: Mapping[str, Any] | None, sentry_path: str | None) -> list[Guard]:
    out: list[Guard] = []
    envs = Counter(r.environment or "none" for r in runs)
    if set(envs) != {env}:
        out.append(Guard("FAIL", "environment", "the log holds " + ", ".join(
            f"{n} runs of {e}" for e, n in envs.most_common()) + f"; expected only {env}"))
    elif env == POST_ENV:
        out.append(Guard("PASS", "environment", f"all {len(runs)} runs are {env}"))
    elif preview:
        out.append(Guard("WARN", "environment", f"PREVIEW of {env} data: never quote it in "
                                                "the post (spec 14.4)"))
    else:
        out.append(Guard("FAIL", "environment", f"the post may only quote {POST_ENV}; pass "
                                                f"--preview to look at {env} data"))

    counts = {short(rel): len(rs) for rel, rs in by_rel.items()}
    same = len(set(counts.values())) == 1
    out.append(Guard("PASS" if same else "WARN", "runs per release",
                     ", ".join(f"{k} {n}" for k, n in counts.items())
                     + ("" if same else ": not equal, so compare rates, not totals")))

    asofs = Counter(str(r.extra.get("prices_asof")) for r in runs if r.extra.get("prices_asof"))
    if not asofs:
        out.append(Guard("WARN", "prices", "no priced run in the log"))
    elif len(asofs) > 1:
        out.append(Guard("FAIL", "prices", "mixed price dates: " + ", ".join(asofs)
                         + " (spec 14.1: one frozen snapshot for the whole collection)"))
    elif next(iter(asofs)) != snapshot_asof:
        out.append(Guard("FAIL", "prices", f"prices as of {next(iter(asofs))}, but the bundled "
                                           f"snapshot is {snapshot_asof} (spec 14.1)"))
    else:
        out.append(Guard("PASS", "prices", f"every priced run uses the snapshot of {snapshot_asof}"))

    skipped = int(getattr(runs, "skipped", 0))
    if skipped:
        out.append(Guard("WARN", "run log", f"{skipped} unreadable lines skipped"))

    hit = {short(rel): len(infra_hit(rs)) for rel, rs in by_rel.items()}
    if any(hit.values()):
        out.append(Guard("WARN", "infrastructure", f"{sum(hit.values())} runs hit a GitHub rate "
                         "limit or timeout (" + ", ".join(f"{k} {n}" for k, n in hit.items())
                         + "): kept and labelled (spec 14.6); their spend includes "
                         "infrastructure failures"))
    else:
        out.append(Guard("PASS", "infrastructure", "no run hit a GitHub rate limit or timeout"))

    if statement is None:
        out.append(Guard("WARN", "statement.txt", "not found (make evidence writes it)"))
    else:
        m = _STATEMENT_HEAD.match(statement)
        if m is None or m.group(1) != agent:
            out.append(Guard("FAIL", "statement.txt", "not a Parline statement for " + agent))
        else:
            try:
                same_text = render(runs, agent, m.group(2), m.group(3)).strip() == statement.strip()
            except NoData:
                same_text = False
            out.append(Guard("PASS" if same_text else "FAIL", "statement.txt",
                             f"{short(m.group(2))} → {short(m.group(3))} matches the run log"
                             if same_text else "differs from the run log: edited, or made "
                             "from another log"))

    if sentry is None:
        out.append(Guard("WARN", "sentry_check", "no evidence covers this log's window (run "
                                                 "tools/sentry_check.py)"))
    else:
        checks = sentry.get("checks") or []
        passed = sum(bool(c.get("ok")) for c in checks)
        out.append(Guard("PASS" if checks and passed == len(checks) else "FAIL", "sentry_check",
                         f"{passed}/{len(checks)} checks pass ({sentry_path})"))
    return out


# ============================================================================== story
def story(runs: Sequence[RunRecord], by_rel: Mapping[str, list[RunRecord]], agent: str,
          regressions: Mapping[str, Any] | None, sentry: Mapping[str, Any] | None
          ) -> tuple[list[Variant], list[str], dict[str, Change | None]]:
    rels = list(by_rel)
    first, last = rels[0], rels[-1]
    second = rels[1] if len(rels) > 1 else None
    changes: dict[str, Change | None] = {}

    def change(a: str, b: str) -> Change | None:
        key = f"{a}→{b}"
        if key not in changes:
            changes[key] = compare(runs, agent, a, b).change
        return changes[key]

    # A: v2's README shortcut, and v2 cost more per success than v1
    if second is None:
        a = Variant("A", False, TITLES["A"], ["needs a second release"])
        found: list[RunRecord] = []
    else:
        found = shortcuts(by_rel[second])
        ch = change(first, second)
        a = Variant("A", bool(found) and ch is not None and ch.lo > 0, TITLES["A"], [
            f"{len(found)} of {len(by_rel[second])} {short(second)} runs took the README "
            "shortcut (get_readme:ok, then an answer with no release evidence)",
            f"{short(first)} → {short(second)} spend per success: "
            + (ch.text() if ch else "no interval")])

    # B: v1's direct guesses work, and v3's mandatory search shows up as detour
    lookups = [r for r in by_rel[first] if r.task == "release_lookup"]
    direct = [r for r in lookups if first_step(r).startswith(DIRECT_OK)]
    s_first, s_last = summarize(first, by_rel[first]), summarize(last, by_rel[last])
    d_first, d_last = s_first.per_run.get("detour", 0.0), s_last.per_run.get("detour", 0.0)
    ch13 = change(first, last) if last != first else None
    b = Variant("B", bool(lookups) and 2 * len(direct) >= len(lookups) and d_last > d_first
                and ch13 is not None and ch13.lo > 0,
                TITLES["B"].format(x=pct(ch13.point) if ch13 else "⟦x%⟧"), [
                    f"{len(direct)} of {len(lookups)} {short(first)} release questions went "
                    "straight to get_latest_release and it worked",
                    f"detour per priced run: {short(first)} {money(d_first)}, "
                    f"{short(last)} {money(d_last)}",
                    f"{short(first)} → {short(last)} spend per success: "
                    + (ch13.text() if ch13 else "no interval")])
    c = Variant("C", True, TITLES["C"], ["neutral: fits any outcome"])

    fallbacks = []
    if not any(first_step(r).startswith(GUESS) for r in lookups):
        fallbacks.append(f"No guessing in {short(first)}: lead with whatever path the model "
                         "does take; the ledger still explains cost.")
    if second is not None and not found:
        fallbacks.append(f"No README shortcut in {short(second)}: the regression section "
                         "becomes \"no regression, and here is the interval that says so\"; "
                         "do not claim one.")
    if not fired_regressions(regressions, sentry):
        fallbacks.append("No Spend Regression issue fired: say so and show the statement "
                         "interval instead.")
    return [a, b, c], fallbacks, changes


# ======================================================================== the sheet
def build(runs: Sequence[RunRecord], *, source: str, env: str = POST_ENV,
          preview: bool = False, agent: str | None = None, statement: str | None = None,
          regressions: Mapping[str, Any] | None = None, sentry: Mapping[str, Any] | None = None,
          sentry_path: str | None = None, snapshot_asof: str | None = None,
          test_count: int | None = None, project: str | None = None) -> Sheet:
    agents = sorted({r.agent for r in runs})
    agent = agent or (agents[0] if len(agents) == 1 else None)
    if agent is None:
        raise ValueError(f"several agents in the log ({', '.join(agents)}): pass --agent")
    mine = [r for r in runs if r.agent == agent]
    rels = releases_of(mine)
    if not rels:
        raise ValueError(f"no runs of {agent} with a release")
    by_rel = {rel: [r for r in mine if r.release == rel] for rel in rels}
    snapshot_asof = snapshot_asof or PriceFeed(FeedConfig(cache_path=None)).asof

    checks = guards(runs, by_rel, env, preview, snapshot_asof, agent, statement, sentry,
                    sentry_path)
    variants, fallbacks, changes = story(mine, by_rel, agent, regressions, sentry)
    summaries = {rel: summarize(rel, rs) for rel, rs in by_rel.items()}

    def per_release(label: str, fn: Any, src: str) -> Row:
        return Row(label, {short(rel): fn(s, by_rel[rel]) for rel, s in summaries.items()}, src)

    hidden = {rel: sum(int(r.extra.get("hidden_tool_failures") or 0) for r in rs)
              for rel, rs in by_rel.items()}
    rows = [
        per_release("⟦statement.txt: runs per release⟧", lambda s, rs: str(s.runs),
                    "runs.jsonl; statement.txt \"runs\""),
        per_release("⟦statement: success⟧", lambda s, rs: f"{s.successes} ({s.success_rate:.0%})",
                    "statement.txt \"success\" (path not broken)"),
        per_release("⟦statement: spend/success⟧", lambda s, rs: _sps(s),
                    "statement.txt \"spend/success\""),
        per_release("⟦statement: over par⟧", lambda s, rs: money(s.over_par),
                    "statement.txt \"over par (excess)\""),
        per_release("⟦statement: median ratio⟧",
                    lambda s, rs: (f"{s.median_ratio:.2f}x (n={s.ratio_n})"
                                   if s.median_ratio is not None else "n/a"),
                    "statement.txt \"median ratio to par\""),
        per_release("⟦statement: shortfall per priced run⟧ (biggest part)",
                    lambda s, rs: _biggest(s), "statement.txt \"shortfall per priced run\""),
        per_release("⟦statement.txt: waste per priced run, per release⟧",
                    lambda s, rs: money(s.per_run.get("waste", 0.0)),
                    "statement.txt \"shortfall per priced run\", waste column"),
        per_release("hidden tool failures", lambda s, rs: str(hidden[s.release]),
                    "runs.jsonl extra.hidden_tool_failures"),
    ]

    first, last = rels[0], rels[-1]
    best = next(v for v in variants if v.supported)
    values = [Value("title ⟦pick after the collection⟧", f"{best.key}: \"{best.title}\"",
                    "Story section below")]
    ch13 = changes.get(f"{first}→{last}")
    if ch13 is not None:
        values += [
            Value("title B ⟦x%⟧", pct(ch13.point) if variants[1].supported else
                  f"not used: title B is not supported ({pct(ch13.point)})",
                  f"statement.txt: {short(first)} → {short(last)} spend/success change"),
            Value("⟦statement.txt: the v1 → v3 diff in spend per success …⟧",
                  f"{_sps(summaries[first])} → {_sps(summaries[last])} per success, "
                  f"{ch13.text()}", "statement.txt \"spend/success\" row"),
        ]
    fired = fired_regressions(regressions, sentry)
    values.append(Value("⟦If a Spend Regression issue fired …⟧",
                        "fired: " + "; ".join(fired) if fired else "did not fire",
                        "regressions.json \"fired\"; sentry_check issues"))
    values.append(Value("⟦runs⟧ (all releases)", str(len(mine)), "runs.jsonl"))
    values.append(Value("⟦runs.jsonl: hidden_tool_failures total⟧", str(sum(hidden.values())),
                        "runs.jsonl extra.hidden_tool_failures"))
    if sentry is not None:
        values.append(Value("⟦re-verify on the collection: … cost table⟧", "; ".join(
            f"{short(str(c.get('release')))}: {c.get('verdict')}"
            for c in sentry.get("cost_observation") or []) or "no cost rows",
            f"{sentry_path}: cost_observation"))
    values.append(Value("⟦src/parline/data/snapshot.json: asof⟧", snapshot_asof,
                        "src/parline/data/snapshot.json"))
    if test_count is not None:
        values.append(Value("`make test` runs ⟦…⟧ tests", f"{test_count:,}",
                            "pytest --collect-only"))

    # the project the Sentry check read wins; else the configured one
    project = str((sentry or {}).get("project") or project or NO_PROJECT)
    broken = sorted((r for r in mine if r.path_verdict == "broken" and cost_of(r) is not None),
                    key=lambda r: (-(cost_of(r) or 0.0), r.ts))[:3]
    leads = [{"release": short(str(r.release)), "task": r.task, "cost": money(cost_of(r) or 0.0),
              "motifs": ", ".join(r.motifs) or "none", "path": r.signature,
              "trace_id": r.trace_id, "top_span": r.top_span,
              "open": f"sentry trace view {project}/{r.trace_id} -w"} for r in broken]
    return Sheet(source=source, environment=env, preview=preview, releases=[short(r) for r in rels],
                 guards=checks, story=variants, fallbacks=fallbacks, rows=rows, values=values,
                 leads=leads, issues=list((sentry or {}).get("issues") or []))


# ========================================================================= rendering
def markdown(sheet: Sheet) -> str:
    tag = f" (PREVIEW: {sheet.environment} data, never quote)" if sheet.preview else ""
    lines = [f"# Post numbers: `{sheet.source}`{tag}", ""]
    if sheet.preview:
        lines += [f"> **PREVIEW of `{sheet.environment}` data.** Nothing here may appear in "
                  "the post (spec 14.4, 18). It checks the story before the collection.", ""]
    lines += [f"Generated {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} by "
              "`tools/post_numbers.py`. Fill docs/post/draft.md from this file, then search it "
              "for \"⟦\" until none is left.", "",
              f"## Guards{tag}", "", "| | Check | Detail |", "|---|---|---|"]
    lines += [f"| {g.status} | {g.check} | {g.detail} |" for g in sheet.guards]
    rec = sheet.recommended
    lines += ["", f"## Story{tag}", "", f"Recommended title: **{rec.key}**, \"{rec.title}\"", "",
              "| Title | Supported | Why |", "|---|---|---|"]
    lines += [f"| {v.key} | {'yes' if v.supported else 'no'} | {'; '.join(v.why)} |"
              for v in sheet.story]
    lines += ["", "Spec 15.3 fallbacks that apply:", ""]
    lines += [f"- {f}" for f in sheet.fallbacks] or ["- none"]
    head = " | ".join(sheet.releases)
    lines += ["", f"## Placeholders{tag}", "", f"| Placeholder | {head} | Source |",
              "|---|" + "---|" * len(sheet.releases) + "---|"]
    lines += [f"| {row.placeholder} | " + " | ".join(row.values.get(r, "") for r in sheet.releases)
              + f" | {row.source} |" for row in sheet.rows]
    lines += ["", "| Placeholder | Value | Source |", "|---|---|---|"]
    lines += [f"| {v.placeholder} | {v.value} | {v.source} |" for v in sheet.values]
    lines += ["", "By hand:", ""] + [f"- {p}: {what}" for p, what in BY_HAND]
    lines += ["", f"## Leads for \"What went wrong\"{tag}", ""]
    if sheet.leads:
        lines += ["Most expensive broken runs (screenshot 2 is one of these):", ""]
        lines += [f"{i}. {lead['release']} {lead['task']}, {lead['cost']}, motifs "
                  f"{lead['motifs']}; top span `{lead['top_span']}`\n   path `{lead['path']}`\n"
                  f"   `{lead['open']}`" for i, lead in enumerate(sheet.leads, 1)]
    else:
        lines += ["No broken run in the log."]
    if sheet.issues:
        lines += ["", "Issues in the Sentry window:", ""]
        lines += [f"- {i.get('issue')}: {i.get('events')} events, {i.get('title')}"
                  for i in sheet.issues]
    return "\n".join(lines) + "\n"


# ============================================================================== main
def _read(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.is_file() else None


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--evidence", type=Path, required=True,
                   help="folder with runs.jsonl (evidence/collection-<date>, out/pilot-2, ...)")
    p.add_argument("--env", default=POST_ENV, help=f"environment of the runs (default {POST_ENV})")
    p.add_argument("--preview", action="store_true",
                   help="allow an environment the post may not quote; marks every section")
    p.add_argument("--sentry-check", type=Path,
                   help="sentry_check JSON (default: the newest one covering the log)")
    p.add_argument("--agent", help="agent name, when the log has several")
    p.add_argument("--out", type=Path, help="output file (default <evidence>/post-numbers.md)")
    p.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    p.add_argument("--no-test-count", action="store_true", help="skip pytest --collect-only")
    args = p.parse_args(argv)

    load_dotenv(ROOT / ".env")                 # SENTRY_PROJECT / SENTRY_ORG, as preflight does
    log = args.evidence / "runs.jsonl"
    if not log.is_file():
        print(f"no run log at {log}", file=sys.stderr)
        return 2
    runs = load_runs(str(log))
    if not runs:
        print(f"{log} holds no readable run", file=sys.stderr)
        return 2
    sentry_path = args.sentry_check or find_sentry_check(args.env, runs, EVIDENCE)
    sentry = json.loads(sentry_path.read_text(encoding="utf-8")) if sentry_path else None
    regressions_text = _read(args.evidence / "regressions.json")
    try:
        sheet = build(runs, source=str(args.evidence), env=args.env, preview=args.preview,
                      agent=args.agent, statement=_read(args.evidence / "statement.txt"),
                      regressions=json.loads(regressions_text) if regressions_text else None,
                      sentry=sentry, sentry_path=str(sentry_path) if sentry_path else None,
                      test_count=None if args.no_test_count else count_tests(),
                      project=project_from(os.environ))
    except ValueError as exc:
        print(f"post_numbers: {exc}", file=sys.stderr)
        return 2
    text = markdown(sheet)
    out = args.out or args.evidence / "post-numbers.md"
    out.write_text(text, encoding="utf-8")
    print(json.dumps(asdict(sheet), indent=1, ensure_ascii=False) if args.json else text, end="")
    print(f"written: {out}", file=sys.stderr)
    return 1 if sheet.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
