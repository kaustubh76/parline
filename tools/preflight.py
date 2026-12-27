"""Pre-flight: is everything ready before a pilot or a collection spends money?

    python tools/preflight.py [--project ORG/PROJECT]        # or: make preflight

One table of PASS / WARN / FAIL rows; exit 0 only when nothing FAILs. Checks:

* keys: the variables the runner needs are set (shown as "set (N chars)", never the value);
  the wiring DSN differs from the main one;
* GitHub: the token is accepted (5,000 requests/h, 30 searches/min), the API is reachable
  (10 single-attempt probes of the free ``/rate_limit``; drops are reported as a rate), and
  every question's repository resolves: release questions to a tag the grader can match;
* model: the OpenRouter key is valid and unexpired; the account has credit (bought minus
  used: a key's spending limit is not money, and out of credit the provider refuses calls
  with HTTP 402 mid-run); the model has hosts;
* Sentry (via the authenticated ``sentry`` CLI): both alerts exist, are enabled and are
  scoped to the environment; the dashboard is filtered to it; no Parline issue is left from
  earlier runs (issues group by agent, task and cause, not by environment, so the
  collection's events would join a pilot's issue and its screenshots would mix the two);
* local state: whether the pilot's and the collection's run logs already hold runs.

The project defaults to ``SENTRY_PROJECT``, else ``<SENTRY_ORG>/parline``. Nothing here
changes anything: every call is a read.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import _repo_root  # noqa: F401  (puts the repo root on sys.path for Repo Scout)
import httpx
import sentry_alerts
import sentry_dashboard
from sentry_check import CliError, SentryCli

from agents.repo_scout import net
from agents.repo_scout.agent import MAX_STEPS
from agents.repo_scout.grade import tag_forms
from agents.repo_scout.llm import FREE_ROUTER, is_free
from agents.repo_scout.questions import QUESTIONS
from agents.repo_scout.run import existing_runs, load_dotenv
from parline.config import FeedConfig, ResolverConfig
from parline.pricing.feed import PriceFeed
from parline.pricing.resolve import Resolver

ROOT = Path(__file__).resolve().parent.parent
GITHUB = "https://api.github.com"
ENVIRONMENT = "challenge"
PROBES = 10
BUDGET_USD = 0.75              # spec 8.6: pilot + collection, upper estimate
CALLS_PER_RUN = 3              # measured: 108 model calls in 36 real-model runs (2026-12-26)
REQUIRED = ("SENTRY_DSN", "LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY")


@dataclass(frozen=True)
class Row:
    area: str
    check: str
    status: str                # PASS / WARN / FAIL
    detail: str


def _set(value: str | None) -> str:
    return f"set ({len(value)} chars)" if value else "not set"


# ========================================================================= pure checks
def key_rows(env: Mapping[str, str]) -> list[Row]:
    rows = [Row("keys", k, "PASS" if env.get(k) else "FAIL", _set(env.get(k))) for k in REQUIRED]
    main, wiring = env.get("SENTRY_DSN", ""), env.get("SENTRY_DSN_WIRING", "")
    if not wiring:
        rows.append(Row("keys", "SENTRY_DSN_WIRING", "WARN",
                        "not set: only the synthetic wiring checks need it"))
    elif wiring == main:
        rows.append(Row("keys", "SENTRY_DSN_WIRING", "FAIL",
                        "equals SENTRY_DSN: synthetic runs must go to a separate project"))
    else:
        rows.append(Row("keys", "SENTRY_DSN_WIRING", "PASS", "set, and not the main project"))
    env_name = env.get("SENTRY_ENVIRONMENT", ENVIRONMENT) or ENVIRONMENT
    rows.append(Row("keys", "SENTRY_ENVIRONMENT", "PASS" if env_name == ENVIRONMENT else "WARN",
                    f"{env_name}" + ("" if env_name == ENVIRONMENT else
                                     f": the collection must run in {ENVIRONMENT} (spec 14)")))
    return rows


def github_auth_row(token_set: bool, status: int | None, body: Mapping[str, Any] | None) -> Row:
    if not token_set:
        return Row("github", "token", "FAIL", "GITHUB_TOKEN is not set: anonymous GitHub allows "
                   "60 requests/h and 10 searches/min, too few for a pilot")
    if status is None:
        return Row("github", "token", "FAIL", "could not reach api.github.com to check it")
    if status == 401:
        return Row("github", "token", "FAIL", "rejected by GitHub (401): expired or mistyped")
    res = (body or {}).get("resources") or {}
    core, search = res.get("core") or {}, res.get("search") or {}
    if status != 200 or core.get("limit", 0) < 5000:
        return Row("github", "token", "FAIL", f"not authenticated (HTTP {status}, core limit "
                   f"{core.get('limit')})")
    return Row("github", "token", "PASS", f"authenticated: core {core.get('remaining')}/"
               f"{core.get('limit')} left this hour, search {search.get('limit')}/min")


def reachability_row(ok: Sequence[bool]) -> Row:
    drops = sum(not x for x in ok)
    detail = f"{drops}/{len(ok)} connections dropped"
    if drops == len(ok):
        return Row("github", "reachable", "FAIL", detail + ": api.github.com is unreachable")
    if drops:
        return Row("github", "reachable", "WARN", detail + ": the agent repeats unopened "
                   "connections and counts them (repo_scout.connect_retries)")
    return Row("github", "reachable", "PASS", detail)


def truth_rows(tags: Mapping[str, str | None], exists: Mapping[str, bool]) -> list[Row]:
    """Release repos: a tag with a version the grader can find. Issue repos: they exist."""
    rows = []
    for repo, tag in sorted(tags.items()):
        if tag and any(re.search(r"\d", f) for f in tag_forms(tag)):
            rows.append(Row("github", f"{repo} (release)", "PASS", f"latest release {tag}"))
        else:
            rows.append(Row("github", f"{repo} (release)", "WARN", f"no usable release tag ({tag!r}): the "
                            "grader can't grade this question"))
    for repo, ok in sorted(exists.items()):
        rows.append(Row("github", f"{repo} (issues)", "PASS" if ok else "FAIL",
                        "exists" if ok else "not found: fix the question set"))
    return rows


def account_row(status: int | None, data: Mapping[str, Any], free: bool = False) -> Row:
    """OpenRouter's ``/credits``: what the account bought and used. The balance is what pays
    for calls; a key's ``limit_remaining`` only caps what that key may spend of it. A free
    model (``free``) bills nothing, so no credit is needed: only a negative balance is worth
    a word, since OpenRouter says it *may* get HTTP 402 even on free models."""
    bought, used = data.get("total_credits"), data.get("total_usage")
    if status != 200 or not isinstance(bought, (int, float)) or not isinstance(used, (int, float)):
        return Row("model", "account", "WARN", f"could not read the account's credit (HTTP {status})")
    balance = bought - used
    detail = f"${balance:.2f} of credit (bought ${bought:.2f}, used ${used:.2f})"
    if free:
        if balance < 0:
            return Row("model", "account", "WARN", detail + ": the free model needs none, but "
                       "OpenRouter says a negative balance may get HTTP 402 even on free models; "
                       "the runner stops at the first such refusal")
        return Row("model", "account", "PASS", detail + "; the free model needs none")
    if balance < 0.10:
        return Row("model", "account", "FAIL", detail + ": the key's limit is not money. Add "
                   "credit at openrouter.ai/settings/credits; without it the provider refuses "
                   "calls (HTTP 402) and the runner stops")
    if balance < BUDGET_USD:
        return Row("model", "account", "WARN", detail + f"; the pilot and collection may need "
                   f"up to ${BUDGET_USD:.2f} (spec 8.6)")
    return Row("model", "account", "PASS", detail)


def free_quota_row(key: Mapping[str, Any]) -> Row:
    """``/key``'s ``free_model_daily_requests``: the day's free-model calls. 50 on an account
    that has bought under $10 of credit, 1,000 above; they reset at 00:00 UTC."""
    quota = key.get("free_model_daily_requests") or {}
    left, limit = quota.get("remaining"), quota.get("limit")
    if isinstance(left, bool) or not isinstance(left, int):
        return Row("model", "free calls", "WARN", "could not read today's free-model calls")
    detail = f"{left} of {limit} free calls left today"
    if left < MAX_STEPS:
        return Row("model", "free calls", "FAIL", f"{detail}: fewer than one run can make "
                   f"({MAX_STEPS}). The cap resets at 00:00 UTC (05:30 IST)")
    return Row("model", "free calls", "PASS", f"{detail}, about {left // CALLS_PER_RUN} runs; "
               "the runner stops before the cap (it resets at 00:00 UTC, 05:30 IST)")


def free_model_row(model: str, endpoints: tuple[int | None, Mapping[str, Any]],
                   twin: tuple[int | None, Mapping[str, Any]] | None,
                   priced_as: tuple[str, int] | None) -> Row:
    """A free model bills $0, so Parline prices its calls as the paid model of the same name
    (pricing/resolve.py drops the ``:free``) from the bundled snapshot, as every collection
    run must be (spec 14.1). ``priced_as``: that model and its venue count in the snapshot,
    or None when the snapshot can't price it (then every call would be unpriced). ``twin``:
    the paid model's live endpoints, for information. The free router picks a model per
    call, so its runs can't be compared."""
    if model.strip().lower() == FREE_ROUTER:
        return Row("model", model, "FAIL", "the free router picks a different model for each "
                   "call, so releases can't be compared: name one free model (…:free)")
    status, data = endpoints
    hosts = sorted({str(e.get("provider_name") or "?") for e in data.get("endpoints") or []}
                   if status == 200 else set())
    if not hosts:
        return Row("model", model, "FAIL", f"not available (HTTP {status})")
    where = f"free on {', '.join(hosts)}"
    if priced_as is None:
        return Row("model", model, "FAIL", f"{where}, but the bundled price snapshot has no "
                   "paid model of that name: every call would be unpriced. Pick a free model "
                   "whose paid namesake the snapshot prices")
    paid_id, venues = priced_as
    t_status, t_data = twin or (None, {})
    live = len([e for e in (t_data.get("endpoints") or []) if t_status == 200 and _priced(e)])
    basis = "its catalog price" if venues == 1 else f"{venues} venues"
    return Row("model", model, "PASS", f"{where}; priced as {paid_id} from the bundled snapshot "
               f"({basis}, spec 14.1); {live} paid hosts serve it live")


def snapshot_pricing(model: str) -> tuple[str, int] | None:
    """How the hook will price ``model``: the catalog id it resolves to and that id's venue
    count in the bundled snapshot (the collection's prices), or None if it can't."""
    feed = PriceFeed(FeedConfig(cache_path=None))
    match = Resolver(feed.model_ids(), feed.hf_index(), ResolverConfig()).resolve(model)
    quote = feed.quote(match.model_id) if match is not None else None
    return (quote.model_id, len(quote.venues)) if quote is not None and quote.venues else None


def _priced(endpoint: Mapping[str, Any]) -> bool:
    pricing = endpoint.get("pricing") or {}
    try:
        return float(pricing.get("prompt") or 0) > 0 or float(pricing.get("completion") or 0) > 0
    except (TypeError, ValueError):
        return False


def model_rows(provider: str, model: str, key: tuple[int | None, Mapping[str, Any]],
               endpoints: tuple[int | None, Mapping[str, Any]], now_iso: str,
               credits: tuple[int | None, Mapping[str, Any]] | None = None,
               twin: tuple[int | None, Mapping[str, Any]] | None = None,
               priced_as: tuple[str, int] | None = None) -> list[Row]:
    free = is_free(model)
    rows = []
    if provider != "openrouter":
        rows.append(Row("model", "provider", "WARN", f"{provider or 'unset'}: billed cost and "
                        "serving host come from OpenRouter (spec 8.2) and may be missing"))
    status, data = key
    if status == 200:
        remaining, expires = data.get("limit_remaining"), data.get("expires_at")
        if expires and str(expires) < now_iso:
            rows.append(Row("model", "key", "FAIL", f"expired at {expires}"))
        elif isinstance(remaining, (int, float)) and remaining < 0.10:
            rows.append(Row("model", "key", "FAIL", f"${remaining:.2f} left on the key"))
        elif isinstance(remaining, (int, float)) and remaining < BUDGET_USD:
            rows.append(Row("model", "key", "WARN", f"${remaining:.2f} left; the pilot and "
                            f"collection may need up to ${BUDGET_USD:.2f} (spec 8.6)"))
        else:
            left = "no limit" if remaining is None else f"${remaining:.2f} left under its limit"
            rows.append(Row("model", "key", "PASS", f"valid, {left}"))
    elif status in (401, 403):
        rows.append(Row("model", "key", "FAIL", f"rejected ({status})"))
    elif provider == "openrouter":
        rows.append(Row("model", "key", "FAIL", f"could not check (HTTP {status})"))
    if credits is not None:
        rows.append(account_row(*credits, free=free))
    if free and key[0] == 200:
        rows.append(free_quota_row(key[1]))
    if free:
        rows.append(free_model_row(model, endpoints, twin, priced_as))
        return rows
    status, data = endpoints
    hosts = len(data.get("endpoints") or []) if status == 200 else 0
    rows.append(Row("model", model, "PASS" if hosts else "FAIL",
                    f"{hosts} hosts serve it" if hosts else f"not available (HTTP {status})"))
    return rows


ALERTS = ("Parline: Spend Regression", "Parline: blind spend burst")
LOGGER = "parline"                      # every issue Parline raises (detect/issues.py)


def sentry_rows(project: str, alerts: Sequence[Mapping[str, Any]],
                dashboard_problems: list[str] | None) -> list[Row]:
    """``alerts``: ``sentry_alerts.summarize`` rows. ``dashboard_problems``: None when the
    dashboard does not exist, else ``sentry_dashboard.problems_in`` for the environment."""
    rows = []
    by_name = {a.get("name"): a for a in alerts}
    for name in ALERTS:
        a = by_name.get(name)
        if a is None:
            rows.append(Row("sentry", name, "FAIL", f"missing in {project}: run "
                            "tools/sentry_alerts.py"))
        elif not a.get("enabled"):
            rows.append(Row("sentry", name, "FAIL", "disabled"))
        elif f"environment eq {ENVIRONMENT}" not in (a.get("if") or []):
            rows.append(Row("sentry", name, "WARN", f"not scoped to environment {ENVIRONMENT}"))
        else:
            rows.append(Row("sentry", name, "PASS", f"enabled, environment {ENVIRONMENT}"))
    if dashboard_problems is None:
        rows.append(Row("sentry", "dashboard", "WARN", "missing: run tools/sentry_dashboard.py "
                        "create (needed for the screenshots, not for the runs)"))
    else:
        rows.append(Row("sentry", "dashboard", "WARN" if dashboard_problems else "PASS",
                        "; ".join(dashboard_problems) or
                        f"9 widgets, environment {ENVIRONMENT}"))
    return rows


def issue_rows(project: str, issues: Sequence[Mapping[str, Any]]) -> list[Row]:
    """``issues``: the project's Parline issues (``logger:parline``), from ``sentry issue list``.
    Any of them predates the collection: delete them before ``make collect``."""
    if not issues:
        return [Row("sentry", "issues", "PASS", "no Parline issues yet: the collection's issues "
                    "will hold only its own events")]
    listed = ", ".join(f"{i.get('shortId')} ({i.get('count')} events)" for i in issues[:6])
    more = f" and {len(issues) - 6} more" if len(issues) > 6 else ""
    return [Row("sentry", "issues", "WARN", f"{len(issues)} from earlier runs in {project}: "
                f"{listed}{more}. Issues group by agent, task and cause, not environment, so the "
                "collection's events would join them: delete them before make collect")]


def local_rows(logs: Mapping[str, Mapping[str, int]],
               hints: Mapping[str, str] | None = None) -> list[Row]:
    """``logs``: run log path → runs per release already in it. ``hints``: run log path → what
    to do instead (``make pilot`` refuses a folder that holds runs)."""
    rows = []
    for path, counts in logs.items():
        held = {r: n for r, n in counts.items() if n}
        if held:
            fix = (hints or {}).get(path, "the runner refuses those releases unless --append")
            rows.append(Row("local", path, "WARN", "already holds " + ", ".join(
                f"{n} runs of {r}" for r, n in held.items()) + f": {fix}"))
        else:
            rows.append(Row("local", path, "PASS", "empty: starts clean"))
    return rows


def render(rows: Sequence[Row]) -> str:
    out = ["PARLINE PRE-FLIGHT  (keys are shown as \"set (N chars)\", never their values)", ""]
    out += [f"  {r.status:<4}  {r.area:<6}  {r.check:<34}  {r.detail}" for r in rows]
    n = {s: sum(r.status == s for r in rows) for s in ("FAIL", "WARN", "PASS")}
    verdict = ("ready" if not n["FAIL"] else "fix every FAIL before spending money")
    out += ["", f"{n['FAIL']} FAIL, {n['WARN']} WARN, {n['PASS']} PASS: {verdict}"]
    return "\n".join(out)


def exit_code(rows: Sequence[Row]) -> int:
    return 1 if any(r.status == "FAIL" for r in rows) else 0


# ============================================================================== I/O
def _get(client: httpx.Client, url: str, attempts: int = net.CONNECT_ATTEMPTS
         ) -> tuple[int | None, dict[str, Any]]:
    try:
        r, _ = net.send(lambda: client.get(url), attempts=attempts)
    except httpx.HTTPError:
        return None, {}
    try:
        body = r.json()
    except ValueError:
        body = {}
    return r.status_code, body if isinstance(body, dict) else {}


def github_checks(client: httpx.Client, token_set: bool) -> list[Row]:
    releases = sorted({q.expect_repo for q in QUESTIONS if q.task == "release_lookup"})
    issues = sorted({q.expect_repo for q in QUESTIONS if q.task != "release_lookup"})
    with ThreadPoolExecutor(max_workers=PROBES) as pool:     # independent requests
        auth = pool.submit(_get, client, f"{GITHUB}/rate_limit")
        # probes get their own query string: still the quota-free endpoint, but never
        # mistaken for the auth call (in logs, or in a test that drops only probes)
        probes = [pool.submit(_get, client, f"{GITHUB}/rate_limit?probe={i}", 1)
                  for i in range(PROBES)]
        tags = {r: pool.submit(_get, client, f"{GITHUB}/repos/{r}/releases/latest")
                for r in releases}
        found = {r: pool.submit(_get, client, f"{GITHUB}/repos/{r}") for r in issues}
        status, body = auth.result()
        rows = [github_auth_row(token_set, status, body),
                reachability_row([p.result()[0] is not None for p in probes])]
        truth = {r: (f.result()[1].get("tag_name") if f.result()[0] == 200 else None)
                 for r, f in tags.items()}
        rows += truth_rows(truth, {r: f.result()[0] == 200 for r, f in found.items()})
    return rows


def model_checks(client: httpx.Client, env: Mapping[str, str], now_iso: str) -> list[Row]:
    base, model = env.get("LLM_BASE_URL", "").rstrip("/"), env.get("LLM_MODEL", "")
    provider = env.get("LLM_PROVIDER", "")
    if not base or not model:
        return [Row("model", "endpoint", "FAIL", "LLM_BASE_URL and LLM_MODEL must be set")]
    key = (_get(client, f"{base}/key") if provider == "openrouter" and env.get("LLM_API_KEY")
           else (None, {}))
    funds = (_get(client, f"{base}/credits") if provider == "openrouter" and env.get("LLM_API_KEY")
             else None)
    status, body = _get(client, f"{base}/models/{model}/endpoints")
    twin = None
    if is_free(model) and model.lower().endswith(":free"):
        t_status, t_body = _get(client, f"{base}/models/{model[:-len(':free')]}/endpoints")
        twin = (t_status, t_body.get("data") or {})
    return model_rows(provider, model, (key[0], key[1].get("data") or {}),
                      (status, body.get("data") or {}), now_iso,
                      None if funds is None else (funds[0], funds[1].get("data") or {}), twin,
                      snapshot_pricing(model) if is_free(model) else None)


def sentry_checks(cli_factory: Callable[[], SentryCli], project: str | None) -> list[Row]:
    if not project:
        return [Row("sentry", "project", "WARN", "pass --project ORG/PROJECT (or set "
                    "SENTRY_PROJECT / SENTRY_ORG) to check the alerts and the dashboard")]
    try:
        cli = cli_factory()
        alerts = [sentry_alerts.summarize(r) for r in sentry_alerts.listing(cli, project)]
        found = sentry_dashboard.find(cli, project, sentry_dashboard.TITLE)
        problems = (None if found is None else
                    sentry_dashboard.verify(cli, project, str(found.get("id")), ENVIRONMENT))
        listing = cli.json("issue", "list", project, "--query", f"logger:{LOGGER}",
                           "--fields", "shortId,title,count,firstSeen", "--limit", "100")
    except CliError as exc:
        return [Row("sentry", "cli", "FAIL", f"{exc}"[:160])]
    issues = listing.get("data", []) if isinstance(listing, dict) else []
    return sentry_rows(project, alerts, problems) + issue_rows(project, issues)


FOLDERS = {"PILOT": "out/pilot", "COLLECT": "out"}         # the Makefile's defaults
_TARGET = {"PILOT": "pilot", "COLLECT": "collect"}


def local_checks(root: Path, folders: Mapping[str, str] = FOLDERS) -> list[Row]:
    """The run logs ``make pilot`` / ``make collect`` will write (``folders``: Makefile
    variable → folder). Both targets refuse a folder that already holds runs."""
    releases = [f"repo-scout@v{i}" for i in (1, 2, 3)]
    logs, hints = {}, {}
    for var, folder in folders.items():
        name = f"{folder.rstrip('/')}/runs.jsonl"
        logs[name] = {r: existing_runs(root / name, r) for r in releases}
        hints[name] = (f"make {_TARGET.get(var, var.lower())} refuses this folder; pass "
                       f"{var}=<a fresh folder>")
    return local_rows(logs, hints)


def run(project: str | None, env: Mapping[str, str], now_iso: str,
        folders: Mapping[str, str] = FOLDERS) -> list[Row]:
    token = env.get("GITHUB_TOKEN", "")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "parline-preflight",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    llm_headers = {"Authorization": f"Bearer {env['LLM_API_KEY']}"} if env.get("LLM_API_KEY") else {}
    timeout = httpx.Timeout(15.0, connect=4.0)
    with httpx.Client(headers=headers, timeout=timeout, follow_redirects=True) as gh, \
            httpx.Client(headers=llm_headers, timeout=timeout) as llm, \
            ThreadPoolExecutor(max_workers=3) as pool:          # the three areas are independent
        gh_rows = pool.submit(github_checks, gh, bool(token))
        model = pool.submit(model_checks, llm, env, now_iso)
        sentry = pool.submit(sentry_checks, SentryCli, project)
        return (key_rows(env) + gh_rows.result() + model.result() + sentry.result()
                + local_checks(ROOT, folders))


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--project", help="Sentry org/project (default SENTRY_PROJECT, else "
                   "<SENTRY_ORG>/parline)")
    p.add_argument("--pilot", default=FOLDERS["PILOT"], help="folder `make pilot` will use")
    p.add_argument("--collect", default=FOLDERS["COLLECT"],
                   help="folder `make collect` will use")
    args = p.parse_args(argv)
    load_dotenv(ROOT / ".env")
    env = dict(os.environ)
    project = args.project or env.get("SENTRY_PROJECT") or (
        f"{env['SENTRY_ORG']}/parline" if env.get("SENTRY_ORG") else None)
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    rows = run(project, env, now_iso, {"PILOT": args.pilot, "COLLECT": args.collect})
    print(render(rows))
    return exit_code(rows)


if __name__ == "__main__":
    raise SystemExit(main())
