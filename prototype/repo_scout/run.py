"""Run Repo Scout over a question set for one release.

Real run (sends to your Sentry project):
    export SENTRY_DSN=... LLM_BASE_URL=... LLM_MODEL=... LLM_API_KEY=... GITHUB_TOKEN=...
    python -m repo_scout.run --release v1 --rounds 3

Offline dry run (scripted model + fake GitHub + envelopes written to disk):
    python -m repo_scout.run --release v1 --offline
"""

from __future__ import annotations

import argparse
import json
import os
import uuid

import sentry_sdk
from sentry_sdk.transport import Transport

from pathprint import Pathprint
from parline import Parline, ParBook, PriceFeed
from parline.regression import RegressionWatch
from . import agent
from .llm import OpenAICompatible, Scripted
from .tools import GitHub, make_tools

QUESTIONS = [
    "What is the latest release of the Sentry Python SDK, and when was it published?",
    "What's the newest vLLM release?",
    "Which version of Bun is the latest?",
    "What is the current release of uv, Astral's Python package manager?",
    "Latest version of Pydantic AI?",
    "What is the most recent LangGraph release?",
    "Is there an open issue about a memory leak in vLLM?",
    "Is there an open issue about a memory leak in Bun?",
]

EVIDENCE = {agent.AGENT_NAME: {"get_latest_release", "search_issues"}}


class FileTransport(Transport):
    """Writes every envelope item to a JSONL file instead of sending it."""

    path = "out/envelopes.jsonl"

    def capture_envelope(self, envelope) -> None:  # type: ignore[override]
        with open(self.path, "a", encoding="utf-8") as fh:
            for it in envelope.items:
                fh.write(json.dumps({"type": it.type, "payload": it.payload.json}, default=str) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", choices=["v1", "v2", "v3"], required=True)
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--log", default="out/runs.jsonl")
    ap.add_argument("--hook", choices=["parline", "pathprint"], default="parline")
    ap.add_argument("--live-prices", action="store_true",
                    help="fetch OpenRouter prices live instead of the bundled snapshot")
    a = ap.parse_args()
    os.makedirs("out", exist_ok=True)

    if a.hook == "parline":
        hook = Parline(feed=PriceFeed(live=a.live_prices, cache_path="out/prices.json"),
                       parbook=ParBook(path="out/par.json"),
                       regressions=RegressionWatch(path="out/regressions.json"),
                       evidence=EVIDENCE, local_log=a.log)
    else:
        hook = Pathprint(evidence=EVIDENCE, local_log=a.log)
    init = dict(
        release=f"repo-scout@{a.release}",
        environment=os.environ.get("SENTRY_ENVIRONMENT", "demo"),
        traces_sample_rate=1.0,
        before_send_span=hook,
    )
    if a.offline:
        sentry_sdk.init(dsn="https://public@o0.ingest.sentry.io/0", transport=FileTransport, **init)
        llm = Scripted(release=a.release, seed=a.seed)
        gh = GitHub(transport=__import__("repo_scout.offline", fromlist=["transport"]).transport())
    else:
        sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], **init)
        llm = OpenAICompatible()
        gh = GitHub()

    tools = make_tools(gh, a.release)
    for r in range(a.rounds):
        for i, q in enumerate(QUESTIONS):
            conv = f"rs_{a.release}_{r}_{i}_{uuid.uuid4().hex[:6]}"
            try:
                ans = agent.run(q, llm, tools, a.release, conversation_id=conv)
            except Exception as exc:  # one bad run must not stop the batch
                sentry_sdk.capture_exception(exc)
                ans = f"<crashed: {type(exc).__name__}>"
            last = hook.runs[-1]
            pl = ""
            if "parline_verdict" in last:
                pl = f" | {last['parline_verdict']:12} cost={last.get('cost_mid') or 0:.6f}"
                if last.get("ratio"):
                    pl += f" x{last['ratio']:.2f} par ({last.get('dominant') or '-'})"
            print(f"[{a.release}] {last['verdict']:8} {last['id']}  {last['signature']}{pl}")
            print(f"           Q: {q}\n           A: {ans[:140]}")
    sentry_sdk.flush()


if __name__ == "__main__":
    main()
