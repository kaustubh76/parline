"""Regenerate tests/fixtures/runs_small.jsonl (synthetic, seeded). Run from the repo root."""
import json
import random
from typing import Any

ORDER = ["failure", "waste", "detour", "bloat", "provider"]
PROFILES = {  # release: (p_success, success cost range, failed cost range)
    "v1": (0.75, (0.0019, 0.0032), (0.0035, 0.0052)),
    "v2": (0.55, (0.0019, 0.0027), (0.0015, 0.0022)),
    "v3": (0.92, (0.0016, 0.0022), (0.0020, 0.0030)),
}
PAR = 0.0019


def main() -> None:
    rng = random.Random(20261220)
    t = 1766200000.0
    rows: list[dict[str, Any]] = []
    for rel, (ps, cs, cf) in PROFILES.items():
        for i in range(40):
            ok = rng.random() < ps
            c = round(rng.uniform(*(cs if ok else cf)), 6)
            comps = {k: 0.0 for k in ORDER}
            if ok:
                over = c - PAR
                w = max(0.0, min(over, rng.choice([0, 0, 0.0004, 0.0008]))) if rel == "v1" else 0.0
                comps["waste"] = round(w, 6)
                comps["detour"] = round((over - w) * 0.6, 6)
                comps["bloat"] = round(over - comps["waste"] - comps["detour"], 6)
            else:
                comps["failure"], over = c, c
            ratio = c / PAR
            verdict = ("blind" if not ok else "on_par" if ratio <= 1.25
                       else "over_par" if ratio < 2 else "far_over_par")
            dom = "none" if over <= 0 else max(ORDER, key=lambda k: (comps[k], -ORDER.index(k)))
            motifs = [] if ok else {"v1": ["answered_without_data", "retry_loop"],
                                     "v2": ["ungrounded_answer"], "v3": ["budget_exhausted"]}[rel]
            rows.append({
                "ts": t, "duration_s": round(rng.uniform(8, 25), 2), "release": f"repo-scout@{rel}",
                "environment": "fixture", "agent": "repo-scout",
                "task": "release_lookup" if i % 4 else "issue_search",
                "path_id": "pp_" + format(rng.getrandbits(40), "010x"), "signature": "=>answer",
                "path_verdict": "healthy" if ok else "broken", "motifs": motifs,
                "tool_calls": rng.randint(2, 6), "failed_tool_calls": 0 if ok else rng.randint(1, 3),
                "sentry_tool_errors": 0, "tokens_total": rng.randint(2500, 9000),
                "cost_mid": c, "cost_actual": c, "par": PAR, "par_provisional": False,
                "over_par": round(over, 6), "ratio": round(ratio, 3), "dominant": dom,
                "components": comps, "coverage": 1.0, "verdict": verdict,
                "top_span": format(rng.getrandbits(64), "016x"),
                "host": rng.choice(["DeepInfra", "Together", "Novita"]),
                "trace_id": format(rng.getrandbits(128), "032x"),
                "span_id": format(rng.getrandbits(64), "016x"), "conversation_id": None,
                "conversation_spend": None, "regression": None, "extra": {}})
            t += 17
    with open("tests/fixtures/runs_small.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    for rel in PROFILES:
        rr = [r for r in rows if r["release"].endswith(rel)]
        k = sum(r["path_verdict"] == "healthy" for r in rr)
        print(rel, len(rr), k, round(sum(r["cost_actual"] for r in rr) / k, 6))


if __name__ == "__main__":
    main()
