"""Persistence and the offline reports."""

import json
import os

import pytest

from parline.report.cli import main
from parline.report.statement import load_runs, render
from parline.store import append_jsonl, load_json, save_json

pytestmark = pytest.mark.unit
FIX = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def test_store_roundtrip_and_defaults(tmp_path):
    p = str(tmp_path / "a" / "b.json")
    assert load_json(p, {"x": 1}) == {"x": 1}
    save_json(p, {"y": 2})
    assert load_json(p, None) == {"y": 2}
    assert not [f for f in os.listdir(tmp_path / "a") if f != "b.json"]     # no temp files left
    save_json(None, {"z": 3})                                               # no-op


def test_corrupt_file_is_quarantined_not_fatal(tmp_path):
    p = tmp_path / "par.json"
    p.write_text("{torn")
    assert load_json(str(p), {}) == {}
    assert any(f.startswith("par.json.corrupt-") for f in os.listdir(tmp_path))


def test_append_jsonl(tmp_path):
    p = str(tmp_path / "o" / "runs.jsonl")
    append_jsonl(p, {"a": 1})
    append_jsonl(p, {"a": 2})
    assert [json.loads(x)["a"] for x in open(p)] == [1, 2]


def test_statement_is_deterministic_and_states_sample_sizes():
    runs = load_runs(os.path.join(FIX, "runs_small.jsonl"))
    a = render(runs, "repo-scout", "repo-scout@v1", "repo-scout@v3")
    assert a == render(runs, "repo-scout", "repo-scout@v1", "repo-scout@v3")
    assert "runs" in a and "spend/success" in a and "90%" in a
    for token in ("failure", "waste", "detour", "bloat", "provider"):
        assert token in a


def test_cli_gate_exit_code(tmp_path):
    jsonl = os.path.join(FIX, "runs_small.jsonl")
    assert main(["statement", "--jsonl", jsonl, "--from", "repo-scout@v1", "--to", "repo-scout@v3"]) == 0
    assert main(["statement", "--jsonl", jsonl, "--from", "repo-scout@v1", "--to", "repo-scout@v9"]) == 2
    # Fixture: v3 -> v2 raises spend per success by ~+74% (90% lower bound ~+47%).
    assert main(["statement", "--jsonl", jsonl, "--from", "repo-scout@v3", "--to", "repo-scout@v2",
                 "--fail-above", "0.15"]) == 3
    assert main(["statement", "--jsonl", jsonl, "--from", "repo-scout@v1", "--to", "repo-scout@v3",
                 "--fail-above", "0.15"]) == 0
