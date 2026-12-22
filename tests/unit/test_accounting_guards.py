"""Accounting behaviour the spec requires but the skeleton does not test (spec 10, step 4),
plus regressions for bugs found while building it."""

import pytest

from parline.accounting.ledger import build, classify_run
from parline.accounting.par import ParBook, bootstrap_ci
from parline.config import ParConfig
from parline.conventions import COMPONENTS

pytestmark = pytest.mark.unit


def test_par_is_robust_to_one_50x_outlier(tmp_path):
    """Spec 10 step 4: one runaway run must not move the benchmark."""
    book = ParBook(ParConfig(path=None))
    for i in range(20):
        book.record("a", "t", 0.0020 + (i % 5) * 1e-5, 3, 9.0)
    before = book.get("a", "t")
    book.record("a", "t", 0.0020 * 50, 3, 9.0)
    after = book.get("a", "t")
    assert after.cost == pytest.approx(before.cost, rel=0.01)
    assert after.hi < 0.0025, "the interval must not chase the outlier"


def test_record_racing_a_get_never_leaves_a_stale_cache(monkeypatch):
    """Regression: the first cache guard compared window lengths, which stop changing once
    the window is full, so a record landing mid-computation left a stale par cached."""
    import parline.accounting.par as par_mod
    book = ParBook(ParConfig(path=None, window=5))
    for _ in range(5):
        book.record("a", "t", 1.0, 3, 1.0)
    real = par_mod.bootstrap_ci
    raced = []

    def bootstrap_with_concurrent_record(*args, **kwargs):
        if not raced:                       # another thread records while we compute
            raced.append(True)
            for _ in range(5):
                book.record("a", "t", 2.0, 3, 1.0)
        return real(*args, **kwargs)

    monkeypatch.setattr(par_mod, "bootstrap_ci", bootstrap_with_concurrent_record)
    assert book.get("a", "t").cost == 1.0   # computed from the rows it read: fine
    assert book.get("a", "t").cost == 2.0   # but it must not have been cached


def test_keys_with_slashes_round_trip(tmp_path):
    path = str(tmp_path / "par.json")
    book = ParBook(ParConfig(path=path))
    book.record("org/agent", "task", 0.002, 3, 1.0)
    assert "org/agent/task" in book.snapshot()
    assert ParBook(ParConfig(path=path)).get("org/agent", "task").n == 1


def test_non_finite_runs_never_enter_par():
    book = ParBook(ParConfig(path=None))
    book.record("a", "t", float("nan"), 3, 1.0)
    book.record("a", "t", float("inf"), 3, 1.0)
    book.record("a", "t", -1.0, 3, 1.0)
    assert book.get("a", "t") is None


def test_corrupt_state_starts_empty(tmp_path):
    p = tmp_path / "par.json"
    p.write_text('{"runs": {"a/t": [[0.1, "x", null]]}}')
    assert ParBook(ParConfig(path=str(p))).get("a", "t") is None


def test_bootstrap_single_value_and_degenerate():
    assert bootstrap_ci([0.5]) == (0.5, 0.5)
    assert bootstrap_ci([0.5] * 10, seed_key="k") == (0.5, 0.5)


# ------------------------------------------------------------------ ledger
def test_partial_coverage_prices_what_it_can(steps):
    s = steps().chat(0.001).tool("x").chat(None).tool("y").answer(0.001).done()
    from parline.types import Par
    p = Par(cost=0.002, lo=0, hi=1, calls=2, duration_s=1.0, n=9, provisional=False)
    L = build(s, p, broken=False, duration_s=1.0)
    assert (L.priced_calls, L.unpriced_calls, L.coverage) == (2, 1, pytest.approx(2 / 3))
    assert L.cost_mid == pytest.approx(0.002) and L.over_par == pytest.approx(0.0)


def test_broken_run_that_cost_nothing_has_no_dominant(steps):
    s = steps().chat(0.0).answer(0.0).done()
    L = build(s, None, broken=True, duration_s=1.0)
    assert L.over_par == 0 and L.dominant == "none"
    assert classify_run(L, broken=True) == "blind"


def test_broken_run_without_par_is_still_all_failure(steps):
    L = build(steps().chat(0.001).answer(0.002).done(), None, broken=True, duration_s=1.0)
    assert L.components["failure"] == pytest.approx(0.003) and L.par is None
    assert set(L.components) == set(COMPONENTS)


def test_unpriced_run_reports_unknown_not_zero(steps):
    L = build(steps().chat(None).answer(None).done(), None, broken=False, duration_s=1.0)
    assert L.cost_actual is None and L.over_par is None and L.components == {}


def test_duration_over_par(steps):
    from parline.types import Par
    p = Par(cost=0.002, lo=0, hi=1, calls=2, duration_s=10.0, n=9, provisional=False)
    L = build(steps().chat(0.001).answer(0.001).done(), p, broken=False, duration_s=14.5)
    assert L.duration_over_s == pytest.approx(4.5)


def test_par_keeps_learning_when_its_state_cannot_be_saved(monkeypatch):
    """Review finding: a failed save (read-only or full disk) raised out of ``record`` and
    aborted the hook's whole agent-span handler. A per-run save is best effort: the run
    still teaches par in memory; only ``flush`` (at exit) reports the failure."""
    import parline.store as store

    def unwritable(path, data):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(store, "save_json", unwritable)
    book = ParBook(ParConfig(path="/nonexistent/par.json"))
    for _ in range(3):
        book.record("a", "t", 0.002, 3, 9.0)        # must not raise
    assert book.get("a", "t").n == 3
    with pytest.raises(OSError):
        book.flush()
