"""Spec 5.5 issue contracts and 6.9 Spend Regression."""

import random

import pytest

from parline.config import RegressionConfig
from parline.detect.issues import (
    blind_spend_event,
    fingerprint,
    money,
    over_par_event,
    regression_event,
    title,
)
from parline.detect.regression import RegressionWatch, bootstrap_change, spend_per_success
from parline.types import Ledger, PathResult, Regression, RunRecord

pytestmark = pytest.mark.unit


def rec(release="v2", cost=0.002, ok=True, i=0, **kw):
    base = dict(ts=float(i), duration_s=10.0, release=f"repo-scout@{release}", environment="test",
                agent="repo-scout", task="release_lookup", path_id="pp_0123456789",
                signature="=>answer", path_verdict="healthy" if ok else "broken", motifs=[],
                tool_calls=2, failed_tool_calls=0, sentry_tool_errors=0, tokens_total=3000,
                cost_mid=cost, cost_actual=cost, par=0.002, par_provisional=False,
                over_par=cost - 0.002, ratio=cost / 0.002, dominant="none",
                components={"failure": 0.0 if ok else cost, "waste": 0.0, "detour": 0.0,
                            "bloat": 0.0, "provider": 0.0},
                coverage=1.0, verdict="on_par" if ok else "blind", top_span="c1", host="X",
                trace_id="a" * 32, span_id="b" * 16)
    base.update(kw)
    return RunRecord(**base)


PATH = PathResult("pp_0123456789", "get_readme:ok > =>answer", "broken", ("ungrounded_answer",),
                  "answer", 2, 0, 0)


# ------------------------------------------------------------- issues
def test_money_format():
    assert money(0.00214) == "$0.0021" and money(1.234) == "$1.23" and money(-0.0004).endswith("0.0004")


def test_blind_spend_contract():
    L = Ledger(cost_mid=0.0031, cost_actual=0.0031, over_par=0.0031, dominant="failure",
               components={"failure": 0.0031, "waste": 0, "detour": 0, "bloat": 0, "provider": 0},
               priced_calls=3)
    ev = blind_spend_event(rec(ok=False, cost=0.0031), PATH, L, span_id="c" * 16)
    assert title(ev) == "[repo-scout/release_lookup] blind spend: the run failed and $0.0031 bought nothing"
    assert fingerprint(ev) == ["parline", "repo-scout", "release_lookup", "failure"]
    assert ev["level"] == "error" and ev["logger"] == "parline"
    assert ev["contexts"]["trace"] == {"trace_id": "a" * 32, "span_id": "c" * 16}
    assert ev["tags"]["parline.verdict"] == "blind" and ev["culprit"] == "ungrounded_answer"
    assert set(ev["contexts"]["parline_shortfall"]) >= {"failure", "waste", "detour", "bloat", "provider"}


def test_over_par_contract():
    L = Ledger(cost_mid=0.0062, cost_actual=0.0062, par=0.0025, over_par=0.0037, ratio=2.48,
               dominant="waste", top_span="d" * 16, priced_calls=6,
               components={"failure": 0, "waste": 0.0021, "detour": 0.0012, "bloat": 0.0004, "provider": 0})
    ev = over_par_event(rec(cost=0.0062, verdict="far_over_par", dominant="waste"), PATH, L)
    assert title(ev) == ("[repo-scout/release_lookup] 2.5x par: $0.0037 over par, "
                         "mostly retries that bought nothing")
    assert fingerprint(ev) == ["parline", "repo-scout", "release_lookup", "waste"]
    assert ev["level"] == "warning" and ev["contexts"]["trace"]["span_id"] == "d" * 16


def test_regression_contract():
    r = Regression("repo-scout", "release_lookup", "repo-scout@v2", "repo-scout@v1", 0.37, 0.18, 0.61,
                   0.0021, 0.0029, 0.92, 0.71, "failure", 0.0006, 40, 40)
    ev = regression_event(r, "a" * 32, "b" * 16)
    assert title(ev) == ("Spend Regression [repo-scout/release_lookup]: spend per successful run "
                         "+37% in repo-scout@v2")
    assert fingerprint(ev) == ["parline-regression", "repo-scout", "release_lookup", "repo-scout@v2"]
    ctx = ev["contexts"]["spend_regression"]
    assert ctx["baseline"] == "repo-scout@v1" and ctx["driver"] == "failure"
    assert ev["tags"]["parline.kind"] == "spend_regression"


# ---------------------------------------------------------- regression
def test_spend_per_success():
    assert spend_per_success([1, 1, 2], [True, False, True]) == pytest.approx(2.0)
    assert spend_per_success([1.0], [False]) is None


def test_bootstrap_change_detects_obvious_rise():
    base = [(0.002, True)] * 40
    cur = [(0.002, i % 2 == 0) for i in range(40)]          # half the runs fail: x2 per success
    point, lo, hi = bootstrap_change(base, cur, 600, 0.10, "k")
    assert point == pytest.approx(1.0, abs=0.05) and lo > 0.15 and lo <= point <= hi


def _feed(watch, release, n, cost_fn, ok_fn, start=0):
    fired = []
    for i in range(n):
        r = watch.observe(rec(release, cost_fn(i), ok_fn(i), i=start + i))
        if r:
            fired.append((i + 1, r))
    return fired


def test_watch_fires_once_at_a_look(tmp_path):
    w = RegressionWatch(RegressionConfig(path=str(tmp_path / "r.json")))
    assert _feed(w, "v1", 40, lambda i: 0.002, lambda i: True) == []
    fired = _feed(w, "v2", 60, lambda i: 0.002, lambda i: i % 3 != 0, start=100)
    assert len(fired) == 1
    n, r = fired[0]
    assert n in (30, 40, 50, 60)                    # only at looks
    assert r.baseline == "repo-scout@v1" and r.driver == "failure" and r.lo > 0.15


def test_watch_quiet_on_noise(tmp_path):
    rng = random.Random(7)
    w = RegressionWatch(RegressionConfig(path=None))
    _feed(w, "v1", 40, lambda i: rng.uniform(0.0015, 0.0025), lambda i: rng.random() < 0.85)
    fired = _feed(w, "v2", 60, lambda i: rng.uniform(0.0015, 0.0025), lambda i: rng.random() < 0.85,
                  start=100)
    assert fired == []


def test_watch_needs_a_baseline(tmp_path):
    w = RegressionWatch(RegressionConfig(path=None))
    _feed(w, "v1", 10, lambda i: 0.002, lambda i: True)                 # too few for a baseline
    assert _feed(w, "v2", 40, lambda i: 0.01, lambda i: True, start=50) == []


def test_watch_state_survives_restart(tmp_path):
    p = str(tmp_path / "r.json")
    w = RegressionWatch(RegressionConfig(path=p))
    _feed(w, "v1", 40, lambda i: 0.002, lambda i: True)
    w2 = RegressionWatch(RegressionConfig(path=p))
    assert len(_feed(w2, "v2", 30, lambda i: 0.004, lambda i: True, start=100)) == 1


def test_watch_still_fires_when_its_state_cannot_be_saved(monkeypatch):
    """Review finding: ``observe`` marked a release as fired, then its save raised, so the
    regression was lost for good. A per-run save is best effort; ``flush`` still raises."""
    import parline.store as store

    def unwritable(path, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store, "save_json", unwritable)
    w = RegressionWatch(RegressionConfig(path="/nonexistent/r.json"))
    assert _feed(w, "v1", 40, lambda i: 0.002, lambda i: True) == []
    fired = _feed(w, "v2", 30, lambda i: 0.004, lambda i: True, start=100)
    assert len(fired) == 1 and fired[0][1].release == "repo-scout@v2"
    with pytest.raises(OSError):
        w.flush()
