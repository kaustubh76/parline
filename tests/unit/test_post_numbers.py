"""tools/post_numbers.py: the post's numbers and the story check, on hand-made run logs."""

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from parline.report.statement import render, summarize
from tests.unit.test_detect import rec

pytestmark = pytest.mark.unit
_tools = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(_tools))          # its sibling helper, _repo_root
_spec = importlib.util.spec_from_file_location("post_numbers", _tools / "post_numbers.py")
pn = importlib.util.module_from_spec(_spec)
sys.modules["post_numbers"] = pn
_spec.loader.exec_module(pn)

SNAP = "2026-12-20T11:06:43Z"
GUESS = "get_latest_release:ok > =>answer"
SEARCH = "search_repos:ok > get_latest_release:ok > =>answer"
README = "search_repos:ok > get_readme:ok > =>answer"
LIMITED = "search_repos:ok > get_latest_release:ratelimit > get_readme:ratelimit > =>answer"
V1, V2, V3 = "repo-scout@v1", "repo-scout@v2", "repo-scout@v3"


def run(release, i, *, sig, ok=True, cost=0.002, motifs=(), env="challenge", detour=0.0,
        asof=SNAP, hidden=0, task="release_lookup"):
    comps = {"failure": 0.0 if ok else cost, "waste": 0.0, "detour": detour, "bloat": 0.0,
             "provider": 0.0}
    return rec(release, cost, ok, i=i, signature=sig, motifs=list(motifs), environment=env,
               task=task, components=comps, trace_id=f"{i:032x}", top_span=f"{i:016x}",
               extra={"prices_asof": asof, "hidden_tool_failures": hidden})


def story_a(env="challenge"):
    """v2 takes the README shortcut on every other run: half its spend buys nothing."""
    v1 = [run("v1", i, sig=SEARCH, env=env) for i in range(30)]
    v2 = [run("v2", 100 + i, sig=README, ok=False, motifs=["ungrounded_answer"], env=env)
          if i % 2 else run("v2", 100 + i, sig=SEARCH, env=env) for i in range(30)]
    v3 = [run("v3", 200 + i, sig=SEARCH, env=env) for i in range(30)]
    return v1 + v2 + v3


def story_b():
    """v1 guesses owner/repo and it works; v3 always searches first: +50% as detour."""
    v1 = [run("v1", i, sig=GUESS) for i in range(30)]
    v2 = [run("v2", 100 + i, sig=GUESS) for i in range(30)]
    v3 = [run("v3", 200 + i, sig=SEARCH, cost=0.003, detour=0.001) for i in range(30)]
    return v1 + v2 + v3


def flat():
    return [run(rel, n * 100 + i, sig=SEARCH) for n, rel in enumerate(("v1", "v2", "v3"))
            for i in range(30)]


def build(runs, **kw):
    kw.setdefault("snapshot_asof", SNAP)
    return pn.build(runs, source="test", **kw)


def guard(sheet, check):
    return next(g for g in sheet.guards if g.check == check)


def supported(sheet):
    return [v.key for v in sheet.story if v.supported]


# ------------------------------------------------------------------ story
def test_readme_shortcut_and_a_significant_rise_support_title_a():
    sheet = build(story_a())
    assert supported(sheet) == ["A", "C"] and sheet.recommended.key == "A"
    why = next(v for v in sheet.story if v.key == "A").why
    assert why[0].startswith("15 of 30 v2 runs took the README shortcut") and "significant" in why[1]
    assert not any("README shortcut" in f for f in sheet.fallbacks)


def test_rate_limited_readme_calls_are_not_a_shortcut_and_are_flagged():
    """The anonymous pilot's case: v2 'answered from the README' only because GitHub refused."""
    runs = [r if not r.motifs else dataclasses.replace(r, signature=LIMITED) for r in story_a()]
    sheet = build(runs)
    assert "A" not in supported(sheet)
    assert next(v for v in sheet.story if v.key == "A").why[0].startswith("0 of 30 v2 runs")
    assert any(f.startswith("No README shortcut in v2") for f in sheet.fallbacks)
    infra = guard(sheet, "infrastructure")
    assert infra.status == "WARN" and "v2 15" in infra.detail


def test_direct_guesses_and_a_v3_detour_support_title_b():
    sheet = build(story_b())
    assert supported(sheet) == ["B", "C"] and sheet.recommended.key == "B"
    assert sheet.recommended.title.startswith("My agent's fix made every answer cost +50% more")
    assert next(v for v in sheet.values if v.placeholder == "title B ⟦x%⟧").value == "+50%"
    unused = next(v for v in build(story_a()).values if v.placeholder == "title B ⟦x%⟧")
    assert unused.value.startswith("not used: title B is not supported")
    why = next(v for v in sheet.story if v.key == "B").why
    assert why[0] == "30 of 30 v1 release questions went straight to get_latest_release and it worked"


def test_no_story_leaves_the_neutral_title_and_every_fallback():
    sheet = build(flat())
    assert supported(sheet) == ["C"]
    assert [f.split(":")[0] for f in sheet.fallbacks] == [
        "No guessing in v1", "No README shortcut in v2", "No Spend Regression issue fired"]


def test_a_fired_regression_removes_its_fallback():
    for kw in ({"regressions": {"version": 1, "keys": {"repo-scout/release_lookup": {
                    "fired": [V3]}}}},
               {"sentry": {"checks": [{"ok": True}], "issues": [
                   {"issue": "PARLINE-7", "events": 1,
                    "title": "Spend Regression [repo-scout/release_lookup] +50%"}]}}):
        sheet = build(flat(), **kw)
        assert not any(f.startswith("No Spend Regression") for f in sheet.fallbacks)
        fired = next(v for v in sheet.values if v.placeholder.startswith("⟦If a Spend Regression"))
        assert fired.value.startswith("fired: ")


# ------------------------------------------------------------------ guards
def test_the_post_environment_passes_and_any_other_fails_without_preview():
    assert guard(build(story_a()), "environment").status == "PASS"
    assert guard(build(story_a("pilot"), env="pilot"), "environment").status == "FAIL"
    assert build(story_a("pilot"), env="pilot").failed


def test_preview_allows_the_pilot_and_marks_every_section():
    sheet = build(story_a("pilot"), env="pilot", preview=True)
    assert guard(sheet, "environment").status == "WARN" and not sheet.failed
    text = pn.markdown(sheet)
    headings = [line for line in text.splitlines() if line.startswith("#")]
    assert len(headings) == 5 and all("never quote" in h for h in headings)


def test_a_mixed_log_always_fails():
    runs = story_a()[:60] + story_a("pilot")[60:]
    for preview in (False, True):
        assert guard(build(runs, preview=preview), "environment").status == "FAIL"


@pytest.mark.parametrize("dates, status", [
    ((SNAP, SNAP), "PASS"),
    ((SNAP, "2026-12-24T09:00:00Z"), "FAIL"),                 # mixed
    (("2026-12-24T09:00:00Z",) * 2, "FAIL"),                  # live prices, not the snapshot
])
def test_one_frozen_price_snapshot(dates, status):
    runs = story_a()
    runs = [dataclasses.replace(r, extra={**r.extra, "prices_asof": dates[i % 2]})
            for i, r in enumerate(runs)]
    assert guard(build(runs), "prices").status == status


def test_statement_txt_must_still_match_the_log():
    runs = story_a()
    statement = render(runs, "repo-scout", V1, V3)
    assert guard(build(runs, statement=statement), "statement.txt").status == "PASS"
    edited = statement.replace("$0.0020", "$0.0019", 1)
    assert edited != statement
    assert guard(build(runs, statement=edited), "statement.txt").status == "FAIL"
    other = statement.replace(V3, "repo-scout@v9")
    assert guard(build(runs, statement=other), "statement.txt").status == "FAIL"
    assert guard(build(runs), "statement.txt").status == "WARN"            # not there


def test_the_sentry_reconciliation_must_have_passed():
    ok = {"project": "acr-rm/parline", "checks": [{"ok": True}] * 3, "issues": [],
          "cost_observation": [{"release": V1, "verdict": "Sentry kept the billed cost"}]}
    sheet = build(story_a(), sentry=ok, sentry_path="sc.json")
    assert guard(sheet, "sentry_check").status == "PASS"
    cost = next(v for v in sheet.values if "cost table" in v.placeholder)
    assert cost.value == "v1: Sentry kept the billed cost"
    bad = {**ok, "checks": [{"ok": True}, {"ok": False}]}
    assert guard(build(story_a(), sentry=bad, sentry_path="sc.json"), "sentry_check").status == "FAIL"
    assert guard(build(story_a()), "sentry_check").status == "WARN"


# ------------------------------------------------------------------ values
def test_placeholder_values_are_the_statements_own_numbers():
    runs = story_a()
    sheet = build(runs)
    success = next(r for r in sheet.rows if r.placeholder == "⟦statement: success⟧")
    for rel in (V1, V2, V3):
        s = summarize(rel, [r for r in runs if r.release == rel])
        assert success.values[pn.short(rel)] == f"{s.successes} ({s.success_rate:.0%})"
    diff = next(v for v in sheet.values if v.placeholder.startswith("⟦statement.txt: the v1"))
    line = next(x for x in render(runs, "repo-scout", V1, V3).splitlines()
                if x.startswith("spend/success"))
    assert diff.value.split(", ", 1)[1] in line            # same interval text as statement.txt
    total = next(v for v in sheet.values if v.placeholder.startswith("⟦runs⟧"))
    assert total.value == str(len(runs))                    # every release, for the post's intro


def test_leads_are_the_most_expensive_broken_runs():
    runs = story_a()
    costly = 30 + 5                                        # a broken v2 run (odd index)
    assert runs[costly].path_verdict == "broken"
    runs[costly] = dataclasses.replace(runs[costly], cost_actual=0.01)
    leads = build(runs).leads
    assert len(leads) == 3 and leads[0]["trace_id"] == runs[costly].trace_id
    assert leads[0]["open"] == f"sentry trace view <org>/parline/{runs[costly].trace_id} -w"


@pytest.mark.parametrize("environ, project", [
    ({}, "<org>/parline"),                                        # no personal default
    ({"SENTRY_ORG": "acme"}, "acme/parline"),
    ({"SENTRY_ORG": "acme", "SENTRY_PROJECT": "acme/agents"}, "acme/agents"),
])
def test_the_project_follows_the_same_rule_as_preflight(environ, project):
    assert pn.project_from(environ) == project


def test_leads_open_in_the_project_sentry_check_used_else_the_configured_one():
    runs = story_a()
    configured = build(runs, project="acme/parline").leads[0]["open"]
    assert configured.startswith("sentry trace view acme/parline/")
    checked = build(runs, project="acme/parline", sentry={"project": "acme/other", "checks": []},
                    sentry_path="sc.json").leads[0]["open"]
    assert checked.startswith("sentry trace view acme/other/")


def test_find_sentry_check_picks_the_newest_file_covering_the_log(tmp_path):
    runs = story_a()                       # starts at ts 0 minus 10 s, ends at ts 229

    def write(name, window):
        (tmp_path / name).write_text(json.dumps({"window_utc": window}))
    write("sentry-check-challenge-2026-12-01.json", "1969-12-31T23:59:00Z..1970-01-01T01:00:00Z")
    write("sentry-check-challenge-2026-12-02.json", "1969-12-31T23:59:00Z..1970-01-01T00:01:00Z")
    write("sentry-check-pilot-2026-12-03.json", "1969-12-31T23:59:00Z..1970-01-01T01:00:00Z")
    found = pn.find_sentry_check("challenge", runs, tmp_path)
    assert found is not None and found.name == "sentry-check-challenge-2026-12-01.json"


# ------------------------------------------------------------------ CLI
def write_log(folder, runs):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "runs.jsonl").write_text(
        "".join(json.dumps(dataclasses.asdict(r)) + "\n" for r in runs))
    return folder


def test_cli_writes_the_sheet_next_to_the_evidence(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pn, "EVIDENCE", tmp_path)
    folder = write_log(tmp_path / "collection-2026-12-26", story_a())
    (folder / "statement.txt").write_text(render(story_a(), "repo-scout", V1, V3))
    assert pn.main(["--evidence", str(folder), "--no-test-count"]) == 0
    sheet = (folder / "post-numbers.md").read_text()
    assert "Recommended title: **A**" in sheet and "| PASS | statement.txt |" in sheet


def test_cli_refuses_pilot_data_unless_previewed_and_can_write_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setattr(pn, "EVIDENCE", tmp_path)
    folder = write_log(tmp_path / "pilot", story_a("pilot"))
    out = tmp_path / "elsewhere.md"
    assert pn.main(["--evidence", str(folder), "--no-test-count", "--out", str(out)]) == 1
    assert pn.main(["--evidence", str(folder), "--env", "pilot", "--preview",
                    "--no-test-count", "--out", str(out)]) == 0
    assert "PREVIEW" in out.read_text() and not (folder / "post-numbers.md").exists()
    assert pn.main(["--evidence", str(tmp_path / "missing"), "--no-test-count"]) == 2
