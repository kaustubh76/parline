"""parline statement: an execution statement per release, and the diff between two.

    python -m parline.statement --jsonl out/runs.jsonl
    python -m parline.statement --jsonl out/runs.jsonl --from repo-scout@v1 --to repo-scout@v2

Per release and task:
    runs, success rate, spend (market mid), spend per successful run,
    over-par spend split by cause, blind spend (failure + waste) share,
    median ratio to par.
The diff reports the change in spend per successful run with a bootstrap 90%
interval, so "v2 is cheaper" is a measured claim, not three lucky runs.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from .ledger import COMPONENTS


def load(path: str) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(l) for l in fh if l.strip()]


def _m(x: Optional[float]) -> str:
    if x is None:
        return "–"
    sign = "-" if x < 0 else ""
    x = abs(x)
    return f"{sign}${x:.6f}" if x < 0.01 else f"{sign}${x:.4f}"


def _pct(x: Optional[float]) -> str:
    return "–" if x is None else "%.0f%%" % (100 * x)


def per_success(runs: List[Dict[str, Any]]) -> Optional[float]:
    priced = [r for r in runs if r.get("cost_mid") is not None]
    ok = sum(1 for r in priced if r.get("parline_verdict") != "blind")
    if not ok:
        return None
    return sum(r["cost_mid"] for r in priced) / ok


def boot_diff(a: List[Dict], b: List[Dict], n: int = 1000, seed: int = 11
              ) -> Optional[Tuple[float, float, float]]:
    """Relative change in spend per successful run, B vs A, with a 90% interval."""
    base_a, base_b = per_success(a), per_success(b)
    if not base_a or base_b is None:
        return None
    rng = random.Random(seed)
    reps = []
    for _ in range(n):
        ra = per_success([rng.choice(a) for _ in a])
        rb = per_success([rng.choice(b) for _ in b])
        if ra and rb is not None:
            reps.append(rb / ra - 1)
    if not reps:
        return None
    reps.sort()
    return base_b / base_a - 1, reps[int(0.05 * len(reps))], reps[int(0.95 * len(reps)) - 1]


def summary(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    priced = [r for r in runs if r.get("cost_mid") is not None]
    total = sum(r["cost_mid"] for r in priced)
    comp = {c: sum((r.get("components") or {}).get(c, 0.0) for r in priced) for c in COMPONENTS}
    blind = sum(1 for r in priced if r.get("parline_verdict") == "blind")
    ratios = [r["ratio"] for r in priced if r.get("ratio") and r.get("parline_verdict") != "blind"]
    over = sum(r["over_par"] for r in priced if r.get("over_par") is not None)
    return {
        "runs": len(runs), "priced": len(priced),
        "success": 1 - blind / len(priced) if priced else None,
        "spend": total, "per_success": per_success(runs),
        "over_par": over, "components": comp,
        "blind_share": (comp["failure"] + comp["waste"]) / total if total else None,
        "median_ratio": statistics.median(ratios) if ratios else None,
    }


def hosts(runs: List[Dict[str, Any]]) -> str:
    """Host scorecard: price per token is not the bill, cost per *success* is.

    A cheap host that breaks tool calls fails runs, and a failed run's whole
    spend is wasted; ranking hosts by spend per successful run shows it."""
    by: Dict[str, List[Dict]] = defaultdict(list)
    for r in runs:
        if r.get("cost_mid") is not None:
            by[r.get("host") or "unknown"].append(r)
    rows = sorted(by.items(), key=lambda kv: (per_success(kv[1]) is None, per_success(kv[1]) or 0))
    out = ["| host | runs | success | spend per run | spend per success | blind spend |",
           "|---|---:|---:|---:|---:|---:|"]
    for h, rs in rows:
        s = summary(rs)
        out.append("| " + " | ".join([h, str(s["runs"]), _pct(s["success"]),
                                      _m(s["spend"] / s["priced"] if s["priced"] else None),
                                      _m(s["per_success"]), _pct(s["blind_share"])]) + " |")
    return "\n".join(out)


def render(runs: List[Dict[str, Any]], a: Optional[str], b: Optional[str]) -> str:
    out: List[str] = []
    by: Dict[Tuple[str, str], List[Dict]] = defaultdict(list)
    for r in runs:
        by[(r.get("release") or "?", r.get("task") or "default")].append(r)
    out.append("| release | task | runs | success | spend | per success | over par | blind spend | median × par |")
    out.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for (rel, task), rs in sorted(by.items()):
        s = summary(rs)
        out.append("| " + " | ".join([
            rel, task, str(s["runs"]), _pct(s["success"]), _m(s["spend"]),
            _m(s["per_success"]), _m(s["over_par"]), _pct(s["blind_share"]),
            "–" if s["median_ratio"] is None else "%.2f" % s["median_ratio"],
        ]) + " |")
    out.append("")
    out.append("Over-par spend by cause:")
    out.append("")
    out.append("| release | " + " | ".join(COMPONENTS) + " |")
    out.append("|---|" + "---:|" * len(COMPONENTS))
    rels = sorted({r.get("release") or "?" for r in runs})
    for rel in rels:
        s = summary([r for r in runs if (r.get("release") or "?") == rel])
        out.append(f"| {rel} | " + " | ".join(_m(s["components"][c]) for c in COMPONENTS) + " |")
    if a and b:
        ra = [r for r in runs if r.get("release") == a]
        rb = [r for r in runs if r.get("release") == b]
        d = boot_diff(ra, rb)
        out.append("")
        if d:
            est, lo, hi = d
            sure = "significant" if (lo > 0 or hi < 0) else "not significant"
            out.append(f"**{a} → {b}: spend per successful run {100*est:+.1f}% "
                       f"(90% interval {100*lo:+.1f}% .. {100*hi:+.1f}%, {sure}).**")
        else:
            out.append(f"{a} → {b}: not enough priced, successful runs to compare.")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jsonl", required=True)
    ap.add_argument("--from", dest="a")
    ap.add_argument("--to", dest="b")
    ap.add_argument("--hosts", action="store_true", help="host scorecard instead of release statement")
    a = ap.parse_args()
    runs = load(a.jsonl)
    print(hosts(runs) if a.hosts else render(runs, a.a, a.b))


if __name__ == "__main__":
    main()
