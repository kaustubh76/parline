"""pathprint diff: how did agent *behaviour* change between two releases?

    python -m pathprint.diff --from repo-scout@v1 --to repo-scout@v2 --jsonl out/runs.jsonl
    python -m pathprint.diff --from repo-scout@v1 --to repo-scout@v2 \
        --sentry-org my-org --sentry-project 123 [--sentry-host https://us.sentry.io]
        (token in SENTRY_AUTH_TOKEN; scope: org:read / project:read)

Prints two verdicts side by side: what an error-rate and cost dashboard says
about the release, and what the path distribution says.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from collections import defaultdict
from typing import Any, Dict, Iterable, List

import httpx


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_sentry(org: str, project: str, releases: Iterable[str], host: str,
                period: str) -> List[Dict[str, Any]]:
    """Pull one row per (release, path) from the spans dataset (Explore API).

    String attributes are addressed by name; numeric custom attributes use the
    tags[name,number] form. Each row is expanded into ``count`` pseudo-runs
    carrying the per-path mean, so the rest of the diff code is shared.
    """
    token = os.environ["SENTRY_AUTH_TOKEN"]
    rel = ",".join(f'"{r}"' for r in releases)
    params = [
        ("dataset", "spans"), ("statsPeriod", period), ("per_page", "100"),
        ("project", project),
        ("query", f"span.op:gen_ai.invoke_agent has:pathprint.id release:[{rel}]"),
        ("field", "release"), ("field", "pathprint.id"), ("field", "pathprint.signature"),
        ("field", "pathprint.verdict"), ("field", "count()"),
        ("field", "avg(tags[pathprint.tokens.total,number])"),
        ("field", "avg(tags[pathprint.tokens.wasted,number])"),
        ("field", "avg(tags[pathprint.failed_tool_calls,number])"),
        ("field", "avg(span.duration)"),
        ("sort", "-count()"),
    ]
    r = httpx.get(f"{host.rstrip('/')}/api/0/organizations/{org}/events/", params=params,
                  headers={"Authorization": f"Bearer {token}"}, timeout=30)
    r.raise_for_status()
    runs: List[Dict[str, Any]] = []
    for row in r.json().get("data", []):
        n = int(row.get("count()") or 0)
        base = {
            "release": row.get("release"), "id": row.get("pathprint.id"),
            "signature": row.get("pathprint.signature"), "verdict": row.get("pathprint.verdict"),
            "tokens_total": row.get("avg(tags[pathprint.tokens.total,number])") or 0,
            "tokens_wasted": row.get("avg(tags[pathprint.tokens.wasted,number])") or 0,
            "failed_tool_calls": row.get("avg(tags[pathprint.failed_tool_calls,number])") or 0,
            "duration_s": (row.get("avg(span.duration)") or 0) / 1000.0,
            "sentry_tool_errors": None,  # comes from the built-in Tools dashboard
        }
        runs.extend(dict(base) for _ in range(n))
    return runs


def _js_divergence(p: Dict[str, float], q: Dict[str, float]) -> float:
    keys = set(p) | set(q)
    m = {k: 0.5 * (p.get(k, 0) + q.get(k, 0)) for k in keys}

    def kl(a: Dict[str, float]) -> float:
        return sum(a[k] * math.log2(a[k] / m[k]) for k in keys if a.get(k, 0) > 0)

    return 0.5 * kl(p) + 0.5 * kl(q)


def summarise(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(runs) or 1
    paths: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"n": 0, "tokens": 0.0})
    for r in runs:
        p = paths[r["id"]]
        p["n"] += 1
        p["tokens"] += float(r.get("tokens_total") or 0)
        p["signature"] = r["signature"]
        p["verdict"] = r["verdict"]
    errs = [r.get("sentry_tool_errors") for r in runs if r.get("sentry_tool_errors") is not None]
    return {
        "runs": len(runs),
        "share": {k: v["n"] / n for k, v in paths.items()},
        "paths": paths,
        "avg_tokens": sum(float(r.get("tokens_total") or 0) for r in runs) / n,
        "avg_latency_s": sum(float(r.get("duration_s") or 0) for r in runs) / n,
        "sentry_tool_errors_per_run": (sum(errs) / len(errs)) if errs else None,
        "pathprint_failed_per_run": sum(float(r.get("failed_tool_calls") or 0) for r in runs) / n,
        "wasted_token_pct": 100 * sum(float(r.get("tokens_wasted") or 0) for r in runs)
        / max(1.0, sum(float(r.get("tokens_total") or 0) for r in runs)),
        "broken_pct": 100 * sum(r["verdict"] == "broken" for r in runs) / n,
        "degraded_pct": 100 * sum(r["verdict"] == "degraded" for r in runs) / n,
    }


def _pct(a: float, b: float) -> str:
    if not a:
        return "n/a"
    return f"{100 * (b - a) / a:+.0f}%"


def diff(runs: List[Dict[str, Any]], a_rel: str, b_rel: str) -> str:
    A = summarise([r for r in runs if r.get("release") == a_rel])
    B = summarise([r for r in runs if r.get("release") == b_rel])
    if not A["runs"] or not B["runs"]:
        return f"need runs for both releases (got {A['runs']} and {B['runs']})"
    out: List[str] = []
    w = out.append
    w(f"\n=== {a_rel} ({A['runs']} runs)  ->  {b_rel} ({B['runs']} runs) ===\n")
    w("What a cost / error dashboard says:")
    w(f"  avg tokens per run      {A['avg_tokens']:8.0f} -> {B['avg_tokens']:8.0f}   ({_pct(A['avg_tokens'], B['avg_tokens'])})")
    if A["avg_latency_s"] or B["avg_latency_s"]:
        w(f"  avg run latency (s)     {A['avg_latency_s']:8.2f} -> {B['avg_latency_s']:8.2f}   ({_pct(A['avg_latency_s'], B['avg_latency_s'])})")
    if A["sentry_tool_errors_per_run"] is not None and B["sentry_tool_errors_per_run"] is not None:
        w(f"  tool errors per run     {A['sentry_tool_errors_per_run']:8.2f} -> {B['sentry_tool_errors_per_run']:8.2f}"
          "   (spans with error status, as the Tools widget counts them)")
    w("\nWhat the paths say:")
    w(f"  failed tool calls/run   {A['pathprint_failed_per_run']:8.2f} -> {B['pathprint_failed_per_run']:8.2f}   (incl. 200-OK failures)")
    w(f"  wasted tokens           {A['wasted_token_pct']:7.1f}% -> {B['wasted_token_pct']:7.1f}%")
    w(f"  degraded runs           {A['degraded_pct']:7.1f}% -> {B['degraded_pct']:7.1f}%")
    w(f"  BROKEN runs             {A['broken_pct']:7.1f}% -> {B['broken_pct']:7.1f}%   ({B['broken_pct'] - A['broken_pct']:+.1f} pts)")
    jsd = _js_divergence(A["share"], B["share"])
    w(f"  path distribution shift (Jensen-Shannon, 0..1): {jsd:.2f}\n")

    keys = sorted(set(A["share"]) | set(B["share"]),
                  key=lambda k: -abs(B["share"].get(k, 0) - A["share"].get(k, 0)))
    w(f"  {'path':14} {'verdict':9} {'share A':>8} {'share B':>8}  {'':5} signature")
    for k in keys:
        sa, sb = A["share"].get(k, 0), B["share"].get(k, 0)
        tag = "NEW" if sa == 0 else ("GONE" if sb == 0 else "")
        meta = (B["paths"].get(k) or A["paths"].get(k))
        w(f"  {k:14} {meta['verdict']:9} {100*sa:7.0f}% {100*sb:7.0f}%  {tag:5} {meta['signature']}")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="a", required=True)
    ap.add_argument("--to", dest="b", required=True)
    ap.add_argument("--jsonl")
    ap.add_argument("--sentry-org")
    ap.add_argument("--sentry-project", default="-1")
    ap.add_argument("--sentry-host", default="https://sentry.io")
    ap.add_argument("--period", default="14d")
    a = ap.parse_args()
    if a.sentry_org:
        runs = load_sentry(a.sentry_org, a.sentry_project, [a.a, a.b], a.sentry_host, a.period)
    elif a.jsonl:
        runs = load_jsonl(a.jsonl)
    else:
        ap.error("give --jsonl or --sentry-org")
    print(diff(runs, a.a, a.b))


if __name__ == "__main__":
    main()
