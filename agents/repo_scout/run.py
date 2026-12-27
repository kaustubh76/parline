"""Collection runner.

    python -m agents.repo_scout.run --release v2 --runs 40
    python -m agents.repo_scout.run --release v1 --offline --rounds 2
    python -m agents.repo_scout.run --release v3 --runs 12 --hook none   # baseline, no Parline
    python -m agents.repo_scout.run --release v1 --offline --send --runs 40   # wiring project
    SENTRY_ENVIRONMENT=pilot python -m agents.repo_scout.run --release v1 --rounds 1 --out out/pilot

Sets sentry release ``repo-scout@{release}``, environment from SENTRY_ENVIRONMENT,
traces_sample_rate 1.0, before_send_span=Parline(evidence={"repo-scout": EVIDENCE_TOOLS}),
and no trace propagation to GitHub or the model provider (third parties).
Calls sentry_sdk.flush() and Parline.flush() at the end. Prints one summary line
per run: qid, verdict, path verdict, cost, ratio.

Live runs keep their run log and par/regression state in ``out/`` or ``--out``: the
pilot (environment ``pilot``) uses ``out/pilot`` so the collection (environment
``challenge``, spec section 14) starts from clean state and its numbers stand alone.

Refuses to start (exit 1) if: SENTRY_DSN unset (unless --offline), release unknown,
or the run log already holds runs for this release and --append was not given.

Offline mode writes everything under ``out/offline/`` (run log, par, regressions,
and the Sentry envelopes as JSON lines) so synthetic numbers can never mix with
the evidence in ``out/``. Interrupt with Ctrl-C at any time: state is flushed and
the command to resume is printed.

Every run that sends to Sentry also keeps a local copy of what it sent, in
``<state folder>/envelopes.jsonl`` (same format as offline). That is how the site is built
from the collection's real spans (``make site-data REAL=out``). The folder is gitignored and
``make evidence`` never copies the file: it holds raw model output and host names.

``--offline --send`` is the end-to-end check in real Sentry: the same synthetic
runs go to a *separate* project (``SENTRY_DSN_WIRING``), with environment
``wiring``, releases ``repo-scout-wiring@vN`` and state under ``out/wiring/``. It
refuses to start if that DSN is missing or is the main ``SENTRY_DSN``, so synthetic
data can never reach the project the write-up's evidence comes from.

On an OpenRouter free model (``LLM_MODEL=…:free``, see llm.py) the runner reads the day's
free calls left before every run and stops cleanly (exit 75) when fewer than ``--max-steps``
remain, rather than start a run the daily cap would cut off. It also stops (exit 75) when the
provider still refuses for capacity after llm.py has waited it out. Either way it prints the
command to resume; ``--resume`` continues each release where its run log stops.

``--fake-github`` runs the *real* model (OpenRouter: real tool calls, billed cost,
serving host) against the fake GitHub, with the same guard: wiring project, environment
``wiring-llm``, releases ``repo-scout-wiring-llm@vN``, state under ``out/wiring-llm/``.
It proves the live model client end to end, and answers whether Sentry keeps a billed
cost, before a GitHub token exists. The GitHub side is synthetic: never quote its numbers.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import sentry_sdk
from sentry_sdk.transport import HttpTransport, Transport

from parline import Parline, ParlineConfig
from parline.config import FeedConfig, ParConfig, RegressionConfig, ResolverConfig
from parline.detect.issues import money
from parline.pricing.feed import PriceFeed
from parline.pricing.resolve import Resolver

from . import offline
from .agent import AGENT_NAME, MAX_STEPS, ChatModel, RepoScout
from .classifiers import CLASSIFIERS
from .grade import Grader
from .llm import OpenAICompatible, Scripted
from .prompts import EVIDENCE_TOOLS, PROMPTS
from .questions import QUESTIONS, schedule
from .tools import GitHubTools

ROOT = Path(__file__).resolve().parents[2]


def load_dotenv(path: Path) -> None:
    """Minimal KEY=VALUE reader. Never overrides variables already set."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


ENVELOPES = "envelopes.jsonl"
# The provider refused for the account's sake (no credit, bad or revoked key): every later
# run would fail the same way and be logged as the agent's crash. Stop at the first one.
ACCOUNT_REFUSALS = ("HTTP401", "HTTP402", "HTTP403")
# The provider still refused for capacity (HTTP 429) after llm.py waited it out, or the day's
# free-model calls are used up: the next run would be refused too. Stop; resume later.
PROVIDER_BUSY = ("HTTP429",)
EX_TEMPFAIL = 75                    # "try again later" (sysexits.h): busy provider, daily cap
_write_lock = threading.Lock()      # spans and Parline's issue events arrive from several threads


def append_envelope(path: Path, envelope: Any) -> None:
    """Every item of an envelope as one JSON line: {"type": ..., "payload": ...}."""
    lines = "".join(json.dumps({"type": item.headers.get("type"), "payload": item.payload.json},
                               default=str) + "\n" for item in envelope.items)
    with _write_lock, path.open("a", encoding="utf-8") as fh:
        fh.write(lines)


class FileTransport(Transport):
    """Offline: every envelope item as one JSON line. Nothing leaves the machine."""

    def __init__(self, path: Path) -> None:
        super().__init__({})
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def capture_envelope(self, envelope: Any) -> None:
        append_envelope(self.path, envelope)

    def flush(self, timeout: float, callback: Any = None) -> None:
        return None


def tee_transport(path: Path) -> type[HttpTransport]:
    """The SDK's own HTTP transport, which also appends every envelope to ``path`` before
    sending it. A failed local write is reported once and never stops the send: the copy
    is for the site, Sentry is the record."""

    class TeeTransport(HttpTransport):
        envelopes = path
        _warned = False

        def capture_envelope(self, envelope: Any) -> None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                append_envelope(path, envelope)
            except (OSError, TypeError, ValueError) as exc:
                if not TeeTransport._warned:
                    TeeTransport._warned = True
                    print(f"local copy of the spans failed ({path}): {exc}", file=sys.stderr)
            super().capture_envelope(envelope)

    return TeeTransport


def existing_runs(log: Path, release: str) -> int:
    if not log.exists():
        return 0
    n = 0
    with log.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                n += json.loads(line).get("release") == release
            except ValueError:
                continue
    return n


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m agents.repo_scout.run", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--release", required=True, choices=sorted(PROMPTS))
    size = p.add_mutually_exclusive_group()
    size.add_argument("--runs", type=int, help="number of runs (round-robin over the questions)")
    size.add_argument("--rounds", type=int, help=f"rounds of all {len(QUESTIONS)} questions")
    p.add_argument("--offset", type=int, default=0, help="resume a schedule at this run index")
    p.add_argument("--offline", action="store_true", help="scripted model + fake GitHub")
    p.add_argument("--send", action="store_true", help="with --offline: send the synthetic runs to "
                   "the separate wiring project (SENTRY_DSN_WIRING), never the main one")
    p.add_argument("--hook", choices=("parline", "none"), default="parline")
    p.add_argument("--append", action="store_true", help="allow adding to an existing release")
    p.add_argument("--resume", action="store_true", help="continue this release where its run "
                   "log stops: --offset = the runs it already holds, and --append")
    p.add_argument("--live-prices", action="store_true", help="live OpenRouter prices (default: "
                   "the bundled snapshot, for reproducible numbers)")
    p.add_argument("--max-steps", type=int, default=MAX_STEPS)
    p.add_argument("--no-grade", action="store_true", help="skip fetching ground-truth tags")
    p.add_argument("--out", help="live runs: directory for the run log and par/regression "
                   "state (default out/; the pilot uses out/pilot so the collection starts clean)")
    p.add_argument("--fake-github", action="store_true", help="the real model against the fake "
                   "GitHub, sent to the wiring project (SENTRY_DSN_WIRING) as environment "
                   "wiring-llm: exercises the live model client end to end without a GitHub "
                   "token. Synthetic GitHub data: never quote its numbers")
    args = p.parse_args(argv)
    if (args.runs is not None and args.runs < 1) or (args.rounds is not None and args.rounds < 1):
        p.error("--runs/--rounds must be positive")
    if args.resume and args.offset:
        p.error("--resume sets the offset itself: drop --offset")
    if args.send and not args.offline:
        p.error("--send only applies to --offline runs (live runs always go to SENTRY_DSN)")
    if args.out and (args.offline or args.fake_github):
        p.error("--out only applies to live runs (offline and fake-GitHub runs have fixed "
                "directories under out/)")
    if args.fake_github and args.offline:
        p.error("--fake-github uses the real model; --offline uses the scripted one: pick one")
    return args


@dataclass(frozen=True)
class Target:
    """Where a collection's telemetry and local state go."""
    dsn: str
    transport: Transport | type[Transport]  # offline: a file; otherwise HTTP plus a local copy
    environment: str
    out: Path
    release: str


class _Refused(Exception):
    """A run that must not start; the message says why."""


def _wiring_dsn(main_dsn: str, flag: str) -> str:
    """The separate wiring project's DSN. Anything synthetic (a scripted model, a fake
    GitHub) goes there and never to the main project, whose data the write-up quotes."""
    wiring = (os.environ.get("SENTRY_DSN_WIRING") or "").strip()
    if not wiring:
        raise _Refused(f"SENTRY_DSN_WIRING is not set: {flag} needs the separate wiring "
                       "project's DSN.")
    if wiring == main_dsn:
        raise _Refused("SENTRY_DSN_WIRING equals SENTRY_DSN: synthetic runs must never reach "
                       "the main project. Use a separate project's DSN.")
    return wiring


def resolve_target(args: argparse.Namespace) -> Target | str:
    """The run's destination, or the reason it must not start."""
    main_dsn = (os.environ.get("SENTRY_DSN") or "").strip()
    try:
        if args.offline and args.send:
            out = ROOT / "out" / "wiring"
            return Target(_wiring_dsn(main_dsn, "--send"), tee_transport(out / ENVELOPES),
                          "wiring", out, f"{AGENT_NAME}-wiring@{args.release}")
        if args.fake_github:
            out = ROOT / "out" / "wiring-llm"
            return Target(_wiring_dsn(main_dsn, "--fake-github"), tee_transport(out / ENVELOPES),
                          "wiring-llm", out, f"{AGENT_NAME}-wiring-llm@{args.release}")
    except _Refused as exc:
        return str(exc)
    if args.offline:
        out = ROOT / "out" / "offline"
        return Target(main_dsn or "https://offline@o0.ingest.sentry.io/0",
                      FileTransport(out / ENVELOPES), "offline", out,
                      f"{AGENT_NAME}@{args.release}")
    if not main_dsn:
        return "SENTRY_DSN is not set (environment or .env). Use --offline for a wiring check."
    out = ROOT / (args.out or "out")             # an absolute --out replaces ROOT
    return Target(main_dsn, tee_transport(out / ENVELOPES),
                  os.environ.get("SENTRY_ENVIRONMENT", "challenge"), out,
                  f"{AGENT_NAME}@{args.release}")


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    load_dotenv(ROOT / ".env")
    target = resolve_target(args)
    if isinstance(target, str):
        print(target, file=sys.stderr)
        return 1
    token = os.environ.get("GITHUB_TOKEN") or None
    if not (args.offline or args.fake_github) and not token:
        # Anonymous GitHub (60 calls/h, 10 searches/min) would rate-limit mid-run, and every
        # limited call would be recorded as the agent's failure. Refuse before spending.
        print("GITHUB_TOKEN is not set: live runs need it (a fine-grained token with "
              "'Public repositories (read-only)' is enough). Check with `make preflight`.",
              file=sys.stderr)
        return 1
    release_name, out = target.release, target.out
    log = out / "runs.jsonl"
    if args.resume:
        args.offset, args.append = existing_runs(log, release_name), True
    if args.hook == "parline" and not args.append and existing_runs(log, release_name):
        print(f"{log} already holds runs for {release_name}. Pass --append to add to them "
              "(and --offset to resume the schedule), or move the file away.", file=sys.stderr)
        return 1

    fake_github = args.offline or args.fake_github
    transport = offline.github_transport() if fake_github else None
    tools = GitHubTools(args.release, token=None if fake_github else token, transport=transport,
                        search_interval_s=0.0 if fake_github else 2.1)
    try:
        llm = None if args.offline else OpenAICompatible()
    except ValueError as exc:
        print(f"model client: {exc}", file=sys.stderr)
        return 1

    if args.live_prices and llm is not None and args.hook == "parline":
        print(warm_prices(llm.model, out / "prices.json"))
    hook = None
    if args.hook == "parline":
        hook = Parline(ParlineConfig(
            evidence={AGENT_NAME: set(EVIDENCE_TOOLS)},
            classifiers=CLASSIFIERS,
            local_log=str(log),
            feed=FeedConfig(live=args.live_prices, cache_path=str(out / "prices.json")),
            par=ParConfig(path=str(out / "par.json")),
            regression=RegressionConfig(path=str(out / "regressions.json")),
        ))
    sentry_sdk.init(
        dsn=target.dsn,
        transport=target.transport,
        release=release_name,
        environment=target.environment,
        traces_sample_rate=1.0,
        before_send_span=hook,
        # GitHub and the model provider are third parties: no sentry-trace/baggage headers
        # (baggage would hand them our release, environment and DSN key). The httpx
        # integration still records each request as an http.client span.
        trace_propagation_targets=[],
    )

    runs = args.runs or (args.rounds or 1) * len(QUESTIONS)
    questions = schedule(runs, args.offset)
    grader = None if args.no_grade else Grader(tools.latest_tag, questions)
    session = uuid.uuid4().hex[:8]
    wired = f", sent to the wiring project as environment {target.environment}"
    if args.fake_github:
        mode = f"real model, FAKE GitHub (synthetic data: never quote these numbers){wired}"
    elif args.offline:
        mode = f"OFFLINE (synthetic: never quote these numbers){wired if args.send else ''}"
    else:
        mode = "live"
    print(f"{release_name}: {runs} runs from index {args.offset}, {mode}, prices "
          f"{'live' if args.live_prices else 'snapshot'}")

    done = errors = 0
    refused: str | None = None
    busy: str | None = None
    calls_left: int | None = None
    started = time.time()
    try:
        for i, q in enumerate(questions):
            index = args.offset + i
            calls_left = free_calls_left(llm) if not args.offline else None
            if calls_left is not None and calls_left < args.max_steps:
                break                              # a run can make up to max_steps calls
            calls_left = None
            model: ChatModel = (Scripted(offline.plan_for(args.release, q, index))
                                if args.offline or llm is None else llm)
            conversation = f"{args.release}-{session}-r{index // len(QUESTIONS)}"
            agent = RepoScout(args.release, model, tools, max_steps=args.max_steps,
                              conversation_id=conversation, grader=grader)
            result = agent.run_many([q])[0]
            done += 1
            errors += result.error is not None
            print(_summary(index, q.qid, result, hook))
            code = (result.error or "").split(":", 1)[0]
            if code in ACCOUNT_REFUSALS:
                refused = result.error
                break
            if code in PROVIDER_BUSY:
                busy = result.error
                break
    except KeyboardInterrupt:
        print(f"\ninterrupted after {done} runs. Resume with: "
              f"--offset {args.offset + done} --append", file=sys.stderr)
    finally:
        sentry_sdk.flush(timeout=30)
        if hook is not None:
            hook.flush()
        tools.close()
        if llm is not None:
            llm.close()
    print(f"{done} runs in {time.time() - started:.0f}s, {errors} ended in an error; "
          f"run log: {_shown(log) if hook else 'none (--hook none)'}")
    # infrastructure, labelled (spec 14.6): connections that had to be reopened
    print(f"network: {tools.connect_retries} connection retries (GitHub), "
          f"{getattr(llm, 'connect_retries', 0)} (model)")
    waited, wait_s = getattr(llm, "refusals_waited", 0), getattr(llm, "refusal_wait_s", 0.0)
    if waited:
        print(f"provider: {waited} model calls refused for capacity (HTTP 429) and waited out "
              f"({wait_s:.0f}s in all), each then served")
    resume = f"--offset {args.offset + done} --append (or --resume)"
    if calls_left is not None:
        print(f"\nstopped before run {args.offset + done + 1}: {calls_left} free model calls "
              f"left today, and a run can need {args.max_steps}. OpenRouter's free-model cap "
              f"resets at 00:00 UTC (05:30 IST). Resume then with: {resume}", file=sys.stderr)
        return EX_TEMPFAIL
    if busy is not None:
        print(f"\nstopped: the model provider kept refusing the call ({busy[:200]}). That is "
              f"the provider's capacity, not the agent; run {args.offset + done} is in the log "
              f"as a provider crash. Resume later with: {resume}", file=sys.stderr)
        return EX_TEMPFAIL
    if refused is not None:
        print(f"\nstopped: the model provider refused the call ({refused[:200]}). That is the "
              f"account (credit or key), not the agent; run {done} is in the log as a provider "
              "crash. Fix the account (make preflight shows its credit), then run again in a "
              "fresh folder.", file=sys.stderr)
        return 1
    return 0 if done == runs else 130


def warm_prices(model: str, cache: Path, transport: Any = None) -> str:
    """With --live-prices: fetch the live quote for the run's model before the first run and
    save it to the hook's price cache, so every call is priced from the same quote. Without
    it the first calls would get the snapshot's price while the live fetch is in flight. A
    free model is priced as the paid model of its name (pricing/resolve.py). Returns a line
    for the console; a failed fetch leaves the snapshot price, and says so."""
    feed = PriceFeed(FeedConfig(live=True, cache_path=str(cache)))
    feed._transport = transport                      # the feed's documented test seam
    match = Resolver(feed.model_ids(), feed.hf_index(), ResolverConfig()).resolve(model)
    if match is None:
        return f"prices: {model} is not in the price catalog; its calls stay unpriced"
    started = time.time()
    feed.refresh([match.model_id], wait=True)
    fetched, quote = feed.fetched_at(match.model_id), feed.quote(match.model_id)
    if quote is None or fetched is None or fetched < started:
        return (f"prices: the live fetch for {match.model_id} failed; its calls are priced "
                "from the bundled snapshot")
    return (f"prices: live, {match.model_id} at the market of {len(quote.venues)} hosts "
            f"({quote.asof}), saved to {_shown(cache)}")


def free_calls_left(llm: Any) -> int | None:
    """Today's free-model calls left, for a model client that can tell (llm.py), else None."""
    read = getattr(llm, "free_calls_left", None)
    return read() if callable(read) else None


def _shown(path: Path) -> Path:
    return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path


def _summary(index: int, qid: str, result: Any, hook: Parline | None) -> str:
    line = f"{index + 1:4d} {qid:15s}"
    rec = hook.runs[-1] if hook is not None and hook.runs else None
    if rec is not None and rec.trace_id == result.trace_id:
        cost = money(rec.cost_actual) if rec.cost_actual is not None else "unpriced"
        ratio = f"{rec.ratio:.2f}x" if rec.ratio is not None else "-"
        line += f" {rec.verdict:13s} {rec.path_verdict:9s} {cost:>9s} {ratio:>6s}"
    if result.correct is not None:
        line += "  correct" if result.correct else "  WRONG"
    if result.error:
        line += f"  error: {result.error[:60]}"
    return line


if __name__ == "__main__":
    raise SystemExit(main())
