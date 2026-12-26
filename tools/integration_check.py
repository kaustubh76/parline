"""Live check: Parline on the spans Sentry's own OpenAI Agents SDK integration writes.

    # a venv with the library installed (not this checkout on sys.path: its agents/ package
    # would shadow the OpenAI Agents SDK, which installs as `agents` too)
    pip install "parline @ git+https://github.com/kaustubh76/parline" openai-agents
    python tools/integration_check.py [--project ORG/parline-wiring]

A real model (LLM_BASE_URL, LLM_API_KEY, LLM_MODEL from .env; OpenRouter) runs through the
OpenAI Agents SDK with ``OpenAIAgentsIntegration`` and ``before_send_span=Parline()``. Three
scenarios, each its own trace:

1. ``answer``: the release tool returns a release. Its tool span is ``ok``, the model calls
   are priced at the market, the run is not blind.
2. ``notfound``: the same tool returns GitHub's 404 body while its span says ok. Parline
   marks the call ``notfound`` (a hidden failure), the answer has no evidence behind it, so
   the run is blind and raises a Blind spend issue.
3. ``handoff``: a triage agent hands the question to the scout. The triage run ends
   ``=>handoff`` (not "ran out of steps"), and the scout's run is its own.

The agents use Repo Scout's request settings (tool choice auto, temperature 0.2, 700
tokens) and are told to look the release up first; the model is real, so the report says
what it did, and a scenario it did not follow fails its checks. The runs go
to the wiring project only (``SENTRY_DSN_WIRING``; refused if it equals ``SENTRY_DSN``), as
environment ``integration`` and a release unique to this check. Then they are read back
from Sentry and reconciled with what the hook concluded locally. Exit 1 on any failed check.
Report: ``evidence/integration-check-<date>.md`` (not committed: wiring data).
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sentry_check import CliError, SentryCli, _range, typed

from parline import conventions as C

ROOT = Path(__file__).resolve().parent.parent
ENVIRONMENT = "integration"
SCOUT, TRIAGE, TOOL = "scout", "triage", "get_latest_release"
TASK = "release_lookup"
QUESTION = "What is the latest release of psf/requests?"
RELEASE_BODY = {"tag_name": "v2.32.3", "name": "v2.32.3", "published_at": "2024-05-29T15:35:05Z"}
NOT_FOUND_BODY = {"message": "Not Found", "status": "404",
                  "documentation_url": "https://docs.github.com/rest/releases/releases"
                                       "#get-the-latest-release"}
SCENARIOS = ("answer", "notfound", "handoff")
MAX_TOKENS = 700
#: the runs each scenario must produce, by agent name
RUNS_OF = {"answer": (SCOUT,), "notfound": (SCOUT,), "handoff": (TRIAGE, SCOUT)}


# ------------------------------------------------------------------ the checks (pure)
@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class LocalRun:
    """What the hook concluded about one run (from ``Parline.runs``)."""
    scenario: str
    agent: str
    trace_id: str
    verdict: str
    signature: str
    path_verdict: str
    failed_tool_calls: int
    sentry_tool_errors: int
    cost_mid: float | None
    cost_actual: float | None


def local_checks(runs: Sequence[LocalRun]) -> list[Check]:
    out = []
    for scenario in SCENARIOS:
        mine = [r for r in runs if r.scenario == scenario]
        got = tuple(r.agent for r in mine)
        out.append(Check(f"{scenario}: runs", sorted(got) == sorted(RUNS_OF[scenario]),
                         f"{', '.join(got) or 'none'} (expected {', '.join(RUNS_OF[scenario])})"))
        for r in mine:
            out += _run_checks(r)
    return out


def _run_checks(r: LocalRun) -> list[Check]:
    tag = f"{r.scenario}/{r.agent}"
    priced = r.cost_mid is not None and r.cost_mid > 0
    checks = [Check(f"{tag}: model calls priced", priced, f"market cost {r.cost_mid}")]
    if r.agent == TRIAGE:
        checks.append(Check(f"{tag}: ends in a handoff", r.signature.endswith("=>handoff"),
                            r.signature))
        checks.append(Check(f"{tag}: not a failure", r.verdict != "blind"
                            and r.path_verdict != "broken", f"{r.verdict}, {r.path_verdict}"))
    elif r.scenario == "notfound":
        hidden = r.failed_tool_calls - r.sentry_tool_errors
        checks.append(Check(f"{tag}: 404 body read as notfound", f"{TOOL}:notfound" in r.signature,
                            r.signature))
        checks.append(Check(f"{tag}: a hidden failure (span status ok)", hidden >= 1,
                            f"{hidden} hidden of {r.failed_tool_calls} failed"))
        checks.append(Check(f"{tag}: blind", r.verdict == "blind", r.verdict))
    else:
        checks.append(Check(f"{tag}: release read as ok", f"{TOOL}:ok" in r.signature
                            and "notfound" not in r.signature, r.signature))
        checks.append(Check(f"{tag}: not blind", r.verdict != "blind", r.verdict))
    return checks


def _rows(result: Any) -> list[dict[str, Any]]:
    data = result.get("data", []) if isinstance(result, dict) else result
    return [r for r in data or [] if isinstance(r, dict)]


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def sentry_checks(runs: Sequence[LocalRun], agents: Sequence[Mapping[str, Any]],
                  chats: Sequence[Mapping[str, Any]], tools: Sequence[Mapping[str, Any]],
                  issues: Sequence[Mapping[str, Any]]) -> list[Check]:
    """Reconcile what reached Sentry with what the hook concluded. ``agents``: one row per
    agent span (trace, gen_ai.agent.name, parline.verdict, parline.path.signature); ``chats``:
    per trace, count() and the sums of parline.cost.mid and parline.cost.paid; ``tools``: per
    trace and parline.outcome, count(); ``issues``: errors with logger parline (title)."""
    out = []
    seen = {(str(a.get("trace")), str(a.get("gen_ai.agent.name"))): a for a in agents}
    for r in runs:
        a = seen.get((r.trace_id, r.agent))
        tag = f"{r.scenario}/{r.agent}"
        if a is None:
            out.append(Check(f"sentry {tag}: agent span stored", False, f"trace {r.trace_id}"))
            continue
        same = (a.get(C.A_VERDICT) == r.verdict and a.get(C.A_PATH_SIGNATURE) == r.signature)
        out.append(Check(f"sentry {tag}: verdict and path as the hook wrote them", same,
                         f"{a.get(C.A_VERDICT)} / {a.get(C.A_PATH_SIGNATURE)}"))
    mid = typed(C.M_COST_MID)
    paid = typed(C.M_COST_PAID)
    by_trace: dict[str, float] = {}
    paid_total = 0.0
    for c in chats:
        by_trace[str(c.get("trace"))] = by_trace.get(str(c.get("trace")), 0.0) + _num(c.get(f"sum({mid})"))
        paid_total += _num(c.get(f"sum({paid})"))
    for trace in sorted({r.trace_id for r in runs}):
        want = sum(r.cost_mid or 0.0 for r in runs if r.trace_id == trace)
        got = by_trace.get(trace, 0.0)
        scenario = next(r.scenario for r in runs if r.trace_id == trace)
        out.append(Check(f"sentry {scenario}: market cost on the model spans",
                         want > 0 and abs(got - want) <= 1e-9, f"{got:.9f} in Sentry, {want:.9f} local"))
    out.append(Check("sentry: no billed cost on integration spans (sentry-python#8497)",
                     paid_total == 0.0, f"sum of parline.cost.paid = {paid_total}"))
    outcomes = {(str(t.get("trace")), str(t.get(C.T_OUTCOME))): int(_num(t.get("count()")))
                for t in tools}
    for scenario, outcome in (("answer", "ok"), ("notfound", "notfound")):
        traces = {r.trace_id for r in runs if r.scenario == scenario}
        n = sum(v for (trace, o), v in outcomes.items() if trace in traces and o == outcome)
        out.append(Check(f"sentry {scenario}: tool span {outcome}", n >= 1, f"{n} span(s)"))
    blind = [i for i in issues if "blind spend" in str(i.get("title", ""))]
    want_blind = sum(r.verdict == "blind" for r in runs)
    got_blind = sum(int(_num(i.get("count()"))) or 1 for i in blind)
    out.append(Check("sentry: a Blind spend issue event for each blind run",
                     want_blind >= 1 and got_blind == want_blind,
                     f"{got_blind} event(s) for {want_blind} blind run(s)"))
    return out


def render(checks: Sequence[Check], meta: Mapping[str, str]) -> str:
    lines = ["# Integration check: Parline on Sentry's OpenAI Agents SDK integration", ""]
    lines += [f"- {k}: {v}" for k, v in meta.items()]
    lines += ["", "| check | result | detail |", "|---|---|---|"]
    lines += [f"| {c.name} | {'pass' if c.ok else 'FAIL'} | {c.detail} |" for c in checks]
    n = sum(c.ok for c in checks)
    lines += ["", f"{n}/{len(checks)} checks pass."]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ live run
def read_env(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of .env, under the process environment (which wins)."""
    env: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)", line)
            if m and not line.lstrip().startswith("#"):
                env[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return {**env, **os.environ}


def wiring_dsn(env: Mapping[str, str]) -> str:
    wiring, main = (env.get("SENTRY_DSN_WIRING") or "").strip(), (env.get("SENTRY_DSN") or "").strip()
    if not wiring:
        raise SystemExit("SENTRY_DSN_WIRING is not set: this check sends to the wiring project only")
    if wiring == main:
        raise SystemExit("SENTRY_DSN_WIRING equals SENTRY_DSN: a check must never reach the main project")
    return wiring


def run_scenarios(env: Mapping[str, str], release: str, state: str) -> list[LocalRun]:
    """The three scenarios against the real model; returns what the hook concluded."""
    import asyncio

    os.environ["OPENAI_AGENTS_DISABLE_TRACING"] = "1"        # never export to OpenAI
    import sentry_sdk
    from openai import AsyncOpenAI
    from sentry_sdk.integrations.openai_agents import OpenAIAgentsIntegration

    from parline import Parline, ParlineConfig

    # `agents` is the OpenAI Agents SDK here; in this checkout the name is Repo Scout's package
    # (which is why the check runs from a venv with parline installed, not from the repo root)
    sdk: Any = importlib.import_module("agents")
    if not hasattr(sdk, "Runner"):
        raise SystemExit("`agents` here is not the OpenAI Agents SDK (a checkout's agents/ "
                         "package shadows it): run from a venv with parline installed")
    errors = importlib.import_module("agents.exceptions")

    hook = Parline(ParlineConfig(evidence={SCOUT: {TOOL}}).for_tests(state))
    sentry_sdk.init(dsn=wiring_dsn(env), environment=ENVIRONMENT, release=release,
                    traces_sample_rate=1.0, before_send_span=hook,
                    integrations=[OpenAIAgentsIntegration()], trace_propagation_targets=[])
    sentry_sdk.set_attribute("parline.task", TASK)          # reaches every span in scope
    sdk.set_tracing_disabled(True)
    client = AsyncOpenAI(base_url=env["LLM_BASE_URL"], api_key=env["LLM_API_KEY"])
    model = sdk.OpenAIChatCompletionsModel(model=env["LLM_MODEL"], openai_client=client)
    # Repo Scout's own request settings. Without max_tokens OpenRouter reserves the model's
    # maximum completion against the account's credit (HTTP 402); forcing the tool call
    # ("required") sends this model into a long think that ends with nothing (length).
    settings = sdk.ModelSettings(tool_choice="auto", temperature=0.2, max_tokens=MAX_TOKENS)

    def scout(body: Mapping[str, Any]) -> Any:
        @sdk.function_tool(name_override=TOOL)
        def get_latest_release(repo: str) -> str:
            """The latest release of a GitHub repository, as GitHub's API returns it."""
            return json.dumps(body)
        return sdk.Agent(name=SCOUT, model=model, model_settings=settings, tools=[get_latest_release],
                         instructions="Answer with the latest release tag of the repository the "
                                      "user names. Look it up with get_latest_release first.")

    out: list[LocalRun] = []

    async def scenarios() -> None:                  # one event loop: the client's pool lives in it
        for scenario in SCENARIOS:
            body = NOT_FOUND_BODY if scenario == "notfound" else RELEASE_BODY
            agent = scout(body)
            if scenario == "handoff":
                agent = sdk.Agent(name=TRIAGE, model=model, model_settings=settings,
                                  handoffs=[agent],
                                  instructions="Hand every question about releases to scout.")
            before = len(hook.runs)
            sentry_sdk.new_trace()
            try:
                await sdk.Runner.run(agent, QUESTION, max_turns=4)
            except errors.MaxTurnsExceeded:
                pass                                # a budget ending is still a run to judge
            except errors.AgentsException as exc:  # the model misbehaved: the checks show it
                print(f"{scenario}: {type(exc).__name__}: {exc}"[:300], file=sys.stderr)
            sentry_sdk.flush(timeout=30)
            out.extend(LocalRun(scenario, r.agent, r.trace_id, r.verdict, r.signature,
                                r.path_verdict, r.failed_tool_calls, r.sentry_tool_errors,
                                r.cost_mid, r.cost_actual) for r in hook.runs[before:])
        await client.close()

    asyncio.run(scenarios())
    sentry_sdk.flush(timeout=30)
    hook.flush()
    return out


def read_back(cli: SentryCli, project: str, release: str, window: tuple[float, float],
              runs: Sequence[LocalRun], attempts: int = 8, wait_s: float = 20.0) -> dict[str, Any]:
    span = ("explore", project, "--dataset", "spans", "-e", ENVIRONMENT, "-t", _range(window),
            "--fresh", "-n", "1000")
    rel = f'release:"{release}"'
    queries = {
        "agents": (*span, "-F", "trace", "-F", "gen_ai.agent.name", "-F", C.A_VERDICT,
                   "-F", C.A_PATH_SIGNATURE, "-F", "count()", "-q", f"span.op:{C.OP_AGENT} {rel}"),
        "chats": (*span, "-F", "trace", "-F", "count()", "-F", f"sum({typed(C.M_COST_MID)})",
                  "-F", f"sum({typed(C.M_COST_PAID)})", "-q", f"span.op:gen_ai.chat {rel}"),
        "tools": (*span, "-F", "trace", "-F", C.T_OUTCOME, "-F", "count()",
                  "-q", f"span.op:{C.OP_TOOL} {rel}"),
        "issues": ("explore", project, "--dataset", "errors", "-e", ENVIRONMENT, "-t", _range(window),
                   "--fresh", "-n", "100", "-F", "issue", "-F", "title", "-F", "count()",
                   "-q", f"logger:{C.ISSUE_LOGGER} {rel}"),
    }
    got: dict[str, Any] = {}
    for i in range(attempts):                       # ingestion lags a little: wait for it
        got = {name: _rows(cli.json(*args)) for name, args in queries.items()}
        complete = (len(got["agents"]) >= len(runs)
                    and len(got["issues"]) >= sum(r.verdict == "blind" for r in runs))
        if complete or i == attempts - 1:
            break
        time.sleep(wait_s)
    return got


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--project", help="the wiring project (default <SENTRY_ORG>/parline-wiring)")
    p.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = p.parse_args(argv)
    env = read_env(args.env_file)
    missing = [k for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL") if not env.get(k)]
    if missing:
        raise SystemExit("not set: " + ", ".join(missing))
    project = args.project or (f"{env['SENTRY_ORG']}/parline-wiring" if env.get("SENTRY_ORG") else None)
    if not project:
        raise SystemExit("pass --project ORG/parline-wiring (or set SENTRY_ORG)")
    wiring_dsn(env)                                  # refuse before spending anything
    now = dt.datetime.now(dt.timezone.utc)
    release = f"integration-check@{now:%Y%m%dT%H%M%SZ}"
    started = time.time() - 60
    with tempfile.TemporaryDirectory() as state:
        runs = run_scenarios(env, release, state)
    for r in runs:
        print(f"{r.scenario:9} {r.agent:7} {r.verdict:12} {r.signature}")
    checks = local_checks(runs)
    try:
        got = read_back(SentryCli(), project, release, (started, time.time() + 600), runs)
        checks += sentry_checks(runs, got["agents"], got["chats"], got["tools"], got["issues"])
    except CliError as exc:
        checks.append(Check("sentry: read back", False, str(exc)[:200]))
    import importlib.metadata as md
    versions = ", ".join(f"{d} {md.version(d)}" for d in ("parline", "sentry-sdk", "openai-agents", "openai"))
    meta = {"when": now.isoformat(timespec="seconds"), "project": project,
            "environment": ENVIRONMENT, "release": release, "model": env["LLM_MODEL"],
            "versions": versions}
    report = render(checks, meta)
    print("\n" + report)
    path = ROOT / "evidence" / f"integration-check-{now:%Y-%m-%d}.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text(report, encoding="utf-8")
    print(f"written: {path}")
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
