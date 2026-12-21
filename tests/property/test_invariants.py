"""Randomised invariants. Seeded, no extra dependencies (no hypothesis), 500 cases each.

If one fails, the assertion message prints the seed: rerun with that seed alone.
"""

import random

import pytest

from parline.accounting.ledger import build
from parline.conventions import COMPONENTS, OUTCOMES
from parline.path.motifs import analyse
from parline.path.signature import build_signature
from parline.types import Mark, Par, Step

pytestmark = pytest.mark.property
TOOLS = ["search_repos", "get_latest_release", "get_readme", "search_issues"]


def random_run(rng: random.Random) -> list[Step]:
    steps, t = [], 0.0
    n_turns = rng.randint(1, 9)
    for i in range(n_turns):
        last = i == n_turns - 1
        mid = None if rng.random() < 0.05 else rng.uniform(0.0002, 0.003)
        paid = None if mid is None or rng.random() < 0.5 else mid * rng.uniform(0.6, 1.8)
        mark = None if mid is None else Mark("m", "t", 5, mid, mid / 2, "h", "fp8", paid,
                                             "billed" if paid is not None else None)
        outcome = rng.choice(["answer", "answer", "silent", "toolcall"]) if last else "toolcall"
        steps.append(Step("chat", "m", outcome, t, t + 0.4, span_id=f"c{i}", mark=mark))
        t += 0.5
        if not last:
            for _ in range(rng.choice([1, 1, 1, 2])):
                steps.append(Step("tool", rng.choice(TOOLS), rng.choice(OUTCOMES), t, t + 0.4,
                                  span_id=f"t{i}{t}", args_key=rng.choice(["", "a", "b"])))
                t += 0.5
    return steps


@pytest.mark.parametrize("seed", range(500))
def test_ledger_identity(seed):
    rng = random.Random(seed)
    s = random_run(rng)
    p = Par(cost=rng.uniform(0.0005, 0.006), lo=0, hi=1, calls=rng.randint(1, 5), duration_s=5,
            n=20, provisional=False)
    broken = rng.random() < 0.3
    L = build(s, p, broken=broken, duration_s=5.0)
    if L.priced_calls == 0:
        return
    total = sum(L.components[c] for c in COMPONENTS)
    assert total == pytest.approx(L.cost_actual - p.cost if not broken else L.cost_actual,
                                  abs=1e-9), f"seed={seed}"
    assert L.over_par == pytest.approx(total, abs=1e-9), f"seed={seed}"
    if broken:
        assert all(L.components[c] == 0 for c in COMPONENTS if c != "failure"), f"seed={seed}"
    else:
        assert L.components["failure"] == 0, f"seed={seed}"
        assert L.components["waste"] >= 0, f"seed={seed}"
    if L.over_par <= 0:
        assert L.dominant == "none", f"seed={seed}"
    else:
        assert L.components[L.dominant] == max(L.components.values()), f"seed={seed}"


@pytest.mark.parametrize("seed", range(500))
def test_signature_is_stable_and_bounded(seed):
    rng = random.Random(seed)
    s = random_run(rng)
    sig = build_signature(s)
    assert sig == build_signature(list(reversed(s))), f"seed={seed}: order must come from start times"
    assert sig.count(">") <= len(s), f"seed={seed}"
    assert "=>" in sig.split(" > ")[-1], f"seed={seed}"


@pytest.mark.parametrize("seed", range(500))
def test_path_verdict_consistent_with_motifs(seed):
    rng = random.Random(seed)
    r = analyse("a", random_run(rng), evidence_tools={"get_latest_release"})
    if r.verdict == "healthy":
        assert r.motifs == (), f"seed={seed}"
    assert r.failed_tool_calls <= r.tool_calls and r.hidden_failures <= r.failed_tool_calls
