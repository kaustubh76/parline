"""Spec 6.7 / 6.8, including Appendix A (the worked example) as a golden test."""

import pytest

from parline.accounting.ledger import build, classify_run, waste_calls
from parline.accounting.par import ParBook, bootstrap_ci
from parline.config import ParConfig
from parline.conventions import COMPONENTS
from parline.types import Ledger, Par

pytestmark = pytest.mark.unit


def par(cost=0.0030, calls=3, provisional=False):
    return Par(cost=cost, lo=cost * 0.9, hi=cost * 1.1, calls=calls, duration_s=10.0, n=20,
               provisional=provisional)


def total(ledger: Ledger) -> float:
    return sum(ledger.components[c] for c in COMPONENTS)


# ---------------------------------------------------------------- par
def test_bootstrap_is_deterministic_and_brackets_median():
    v = [0.001 * (1 + (i % 7) / 10) for i in range(40)]
    a = bootstrap_ci(v, seed_key="repo-scout/release_lookup")
    b = bootstrap_ci(v, seed_key="repo-scout/release_lookup")
    assert a == b and a[0] <= sorted(v)[20] <= a[1]


def test_par_book_provisional_then_firm(tmp_path):
    book = ParBook(ParConfig(path=str(tmp_path / "par.json")))
    assert book.get("a", "t") is None
    for i in range(4):
        book.record("a", "t", 0.002 + i * 1e-5, 3, 9.0)
    assert book.get("a", "t").provisional
    book.record("a", "t", 0.002, 3, 9.0)
    p = book.get("a", "t")
    assert not p.provisional and p.n == 5 and p.calls == 3 and p.lo <= p.cost <= p.hi


def test_par_window_and_persistence(tmp_path):
    path = str(tmp_path / "par.json")
    book = ParBook(ParConfig(path=path, window=10))
    for i in range(30):
        book.record("a", "t", float(i), 3, 1.0)
    assert book.get("a", "t").n == 10 and book.get("a", "t").cost == pytest.approx(24.5)
    assert ParBook(ParConfig(path=path, window=10)).get("a", "t").cost == pytest.approx(24.5)


def test_pinned_par_wins(tmp_path):
    book = ParBook(ParConfig(path=None, pinned={"a/t": {"cost": 0.004, "calls": 2, "duration_s": 5}}))
    book.record("a", "t", 0.001, 3, 1.0)
    p = book.get("a", "t")
    assert p.pinned and p.cost == 0.004 and not p.provisional


# ------------------------------------------------------------- ledger
def test_appendix_a_worked_example(steps):
    """Spec Appendix A, number for number. Par $0.0030 over 3 calls; a v1 run with one
    waste turn and one extra turn, served locally (no paid price)."""
    s = (steps().chat(0.0010).tool("get_latest_release", "notfound", "a")
         .chat(0.0010)                                    # waste: next tool is the same tool
         .tool("get_latest_release", "notfound", "b")
         .chat(0.0012)                                    # switches to search_repos: productive
         .tool("search_repos", "ok")
         .chat(0.0010).tool("get_latest_release", "ok")
         .answer(0.0010).done())
    L = build(s, par(), broken=False, duration_s=14.0)
    assert L.cost_mid == pytest.approx(0.0052) and L.cost_actual == pytest.approx(0.0052)
    assert L.components["waste"] == pytest.approx(0.0010)
    assert L.components["detour"] == pytest.approx(0.0010)
    assert L.components["bloat"] == pytest.approx(0.0002)
    assert L.components["provider"] == 0 and L.components["failure"] == 0
    assert L.over_par == pytest.approx(0.0022)
    assert total(L) == pytest.approx(L.over_par, abs=1e-12)
    assert round(L.ratio, 2) == 1.73
    assert L.dominant == "waste"                     # tied with detour; tie order breaks it
    assert L.top_span == s[2].span_id and L.waste_calls == 1
    assert classify_run(L, broken=False) == "over_par"


def test_provider_gap_flows_into_actual(steps):
    s = steps().chat(0.0010).tool("x").answer(0.0010, paid=0.0013).done()
    L = build(s, par(cost=0.0020, calls=2), broken=False, duration_s=2.0)
    assert L.cost_actual == pytest.approx(0.0023) and L.components["provider"] == pytest.approx(0.0003)
    assert L.dominant == "provider"


def test_waste_rule_requires_same_next_tool(steps):
    s = (steps().chat().tool("a", "notfound").chat().tool("b", "ok")   # switched tool: productive
         .chat().tool("c", "timeout").chat().tool("c", "ok").answer().done())
    w = waste_calls(s)
    # s = c0 t1(a:notfound) c2 t3(b:ok) c4 t5(c:timeout) c6 t7(c:ok) c8.
    # c2 is followed by a different tool (productive); c4 follows an ok call;
    # c6 sits between a failed c and the retry of c: the only waste turn (spec 6.8).
    assert [x.span_id for x in w] == [s[6].span_id]


def test_broken_run_is_all_failure(steps):
    s = steps().chat(0.001).tool("x", "notfound").answer(0.002, paid=0.0025).done()
    L = build(s, par(), broken=True, duration_s=3.0)
    assert L.components["failure"] == pytest.approx(0.0035)
    assert total(L) == pytest.approx(0.0035) and L.over_par == pytest.approx(0.0035)
    assert L.dominant == "failure" and L.top_span == s[2].span_id
    assert classify_run(L, broken=True) == "blind"


def test_under_par_has_no_dominant(steps):
    s = steps().chat(0.0005).tool("x").answer(0.0005).done()
    L = build(s, par(), broken=False, duration_s=2.0)
    assert L.over_par < 0 and L.dominant == "none"
    assert classify_run(L, broken=False) == "on_par"


def test_no_par_yet_reports_marks_only(steps):
    L = build(steps().chat(0.001).answer(0.001).done(), None, broken=False, duration_s=1.0)
    assert L.cost_mid == pytest.approx(0.002) and L.par is None and L.ratio is None
    assert classify_run(L, broken=False) == "no_par_yet"


def test_unpriced(steps):
    L = build(steps().chat(None).answer(None).done(), par(), broken=False, duration_s=1.0)
    assert L.priced_calls == 0 and L.unpriced_calls == 2
    assert classify_run(L, broken=False) == "unpriced"


@pytest.mark.parametrize("ratio,expected", [(1.0, "on_par"), (1.25, "on_par"), (1.26, "over_par"),
                                            (1.99, "over_par"), (2.0, "far_over_par")])
def test_verdict_thresholds(ratio, expected):
    L = Ledger(cost_mid=ratio, cost_actual=ratio, par=1.0, over_par=ratio - 1, ratio=ratio,
               priced_calls=1)
    assert classify_run(L, broken=False) == expected
