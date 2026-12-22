"""Statement, host scorecard, CLI and regression behaviour beyond the skeleton contract."""

import json
import math
import os

import pytest

from parline.config import FeedConfig, RegressionConfig
from parline.detect.issues import pct
from parline.detect.regression import RegressionWatch, bootstrap_change
from parline.pricing.feed import PriceFeed
from parline.report.cli import main
from parline.report.hosts import scorecard
from parline.report.statement import compare, load_runs, render
from tests.unit.test_detect import rec

pytestmark = pytest.mark.unit
FIX = os.path.join(os.path.dirname(__file__), "..", "fixtures", "runs_small.jsonl")


# ------------------------------------------------------------------ statement
def test_every_change_in_the_statement_carries_an_interval():
    text = render(load_runs(FIX), "repo-scout", "repo-scout@v1", "repo-scout@v3")
    change_lines = [ln for ln in text.splitlines() if ln.lstrip().startswith("spend/success")
                    or "/success  →" in ln]
    assert len(change_lines) == 3                       # overall + one per task
    for line in change_lines:
        assert "(90%:" in line and ("significant" in line), line


def test_statement_matches_the_fixture_story():
    runs = load_runs(FIX)
    down = compare(runs, "repo-scout", "repo-scout@v1", "repo-scout@v3")
    up = compare(runs, "repo-scout", "repo-scout@v3", "repo-scout@v2")
    assert down.change.hi < 0 and down.change.significant
    assert up.change.lo > 0.15                         # tools/make_fixture_runs.py: ~+74%
    assert down.a.runs == down.b.runs == 40


def test_malformed_lines_are_skipped_and_reported(tmp_path):
    p = tmp_path / "runs.jsonl"
    good = open(FIX).readline()
    p.write_text(good + "{torn\n" + json.dumps({"agent": "x"}) + "\n" + good)
    runs = load_runs(str(p))
    assert len(runs) == 2 and runs.skipped == 2


def test_cli_needs_an_agent_when_the_log_has_several(tmp_path, capsys):
    p = tmp_path / "runs.jsonl"
    rows = [json.loads(x) for x in open(FIX)][:4]
    rows[0]["agent"] = "other"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert main(["statement", "--jsonl", str(p), "--from", "repo-scout@v1", "--to", "repo-scout@v1"]) == 1
    assert "--agent" in capsys.readouterr().err


def test_cli_bad_usage_is_exit_1(capsys):
    assert main(["statement", "--jsonl", FIX]) == 1
    assert main([]) == 1


def test_cli_par_and_hosts(tmp_path, capsys):
    assert main(["par", "--path", str(tmp_path / "none.json")]) == 2
    assert main(["hosts", "--jsonl", FIX]) == 0
    out = capsys.readouterr().out
    assert "served hosts" in out and "market for your token mix" in out and "cheapest" in out


def test_scorecard_flags_the_host_used_and_quantization_differences():
    feed = PriceFeed(FeedConfig(cache_path=None))
    r = rec(host="DeepInfra")
    r.extra.update(tokens_in=10_000, tokens_out=1_000, model_id="qwen/qwen3.8-27b")
    text = scorecard([r], feed, "qwen/qwen3.8-27b")
    used = next(line for line in text.splitlines() if "you used this host" in line)
    assert used.strip().startswith("DeepInfra")
    assert "not equivalent" in text and "10,000 input + 1,000 output" in text


def test_pct_never_prints_nan():
    assert pct(math.inf) == "+∞%" and pct(-0.25) == "−25%" and pct(0.37) == "+37%"


# ------------------------------------------------------------------ regression
def test_zero_successes_after_a_finite_baseline_fires_with_infinite_change(tmp_path):
    w = RegressionWatch(RegressionConfig(path=None))
    for i in range(30):
        w.observe(rec("v1", 0.002, True, i=i))
    fired = [w.observe(rec("v2", 0.002, False, i=100 + i)) for i in range(30)]
    reg = next(r for r in fired if r)
    assert math.isinf(reg.change) and reg.driver == "failure" and reg.success_after == 0


def test_bootstrap_change_never_returns_nan():
    base = [(0.002, i % 4 != 0) for i in range(8)]
    cur = [(0.002, i % 5 == 0) for i in range(8)]       # very few successes: inf resamples
    point, lo, hi = bootstrap_change(base, cur, 300, 0.1, "k")
    assert not any(math.isnan(x) for x in (point, lo, hi)) and lo <= point <= hi


def test_releases_are_compared_in_first_seen_order_not_by_name(tmp_path):
    w = RegressionWatch(RegressionConfig(path=None))
    for i in range(30):
        w.observe(rec("z-old", 0.002, True, i=i))
    for i in range(30):
        w.observe(rec("a-new", 0.002, True, i=100 + i))
    fired = [w.observe(rec("b-newest", 0.004, True, i=200 + i)) for i in range(30)]
    assert next(r for r in fired if r).baseline == "repo-scout@a-new"


def test_runs_without_release_or_cost_are_ignored():
    w = RegressionWatch(RegressionConfig(path=None))
    unpriced = rec(release="v1")
    unpriced.cost_mid = unpriced.cost_actual = None
    assert w.observe(unpriced) is None
    r = rec()
    r.release = None
    assert w.observe(r) is None


def test_scorecard_success_counts_every_run_not_only_priced_ones():
    """Review finding: successes were counted among priced runs only but divided by all runs,
    so a host with unpriced runs showed a lower success rate than it had."""
    feed = PriceFeed(FeedConfig(cache_path=None))
    runs = [rec(host="H", i=i) for i in range(5)]
    runs += [rec(host="H", i=10 + i, cost_mid=None, cost_actual=None,
                 over_par=None, ratio=None) for i in range(5)]
    row = next(line for line in scorecard(runs, feed, "qwen/qwen3.8-27b").splitlines()
               if line.strip().startswith("H "))
    runs_col, success_col = row.split()[1:3]
    assert (runs_col, success_col) == ("10", "100%"), row
