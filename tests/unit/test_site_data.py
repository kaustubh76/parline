"""The site's data files (site/src/data/*.json) come from the real Parline code.

* Deterministic files must match a fresh export: a change to the ledger, the formatters,
  write_cost, the config or the price snapshot fails here until `npm run data` is re-run,
  so the site can never show a rule the library no longer follows.
* demo.json is checked for shape and for the attribute whitelist: nothing that identifies a
  machine (host name, thread, command line, local path) and never the pilot's runs.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_DATA = _ROOT / "site" / "src" / "data"
_spec = importlib.util.spec_from_file_location("site_data", _ROOT / "tools" / "site_data.py")
assert _spec and _spec.loader
sd = importlib.util.module_from_spec(_spec)
sys.modules["site_data"] = sd
_spec.loader.exec_module(sd)

pytestmark = pytest.mark.unit


def _load(name: str) -> dict:
    return json.loads((_DATA / name).read_text("utf-8"))


@pytest.mark.parametrize("name", sorted(sd.DETERMINISTIC))
def test_committed_file_matches_a_fresh_export(name: str) -> None:
    fresh = json.loads(sd.dumps(sd.DETERMINISTIC[name]()))
    assert sd.close(_load(name), fresh), f"{name} is stale: run `npm run data` in site/"


def test_appendix_a_is_the_spec_worked_example() -> None:
    case = next(c for c in _load("ledger_golden.json")["cases"] if c["name"] == "appendix_a")
    e = case["expected"]
    assert e["over_par"] == pytest.approx(0.0022)
    assert e["ratio"] == pytest.approx(1.7333, abs=1e-4)
    assert e["dominant"] == "waste"                   # tied with detour; waste wins the tie
    assert e["components"]["waste"] == pytest.approx(0.0010)
    assert e["components"]["detour"] == pytest.approx(0.0010)
    assert e["components"]["bloat"] == pytest.approx(0.0002)
    assert e["waste_calls"] == 1 and e["verdict"] == "over_par" and e["issue"] is None


def test_goldens_cover_every_verdict_and_cause() -> None:
    cases = _load("ledger_golden.json")["cases"]
    verdicts = {c["expected"]["verdict"] for c in cases}
    assert verdicts == {"on_par", "over_par", "far_over_par", "blind", "no_par_yet", "unpriced"}
    dominants = {c["expected"]["dominant"] for c in cases}
    assert dominants >= {"none", "failure", "waste", "detour", "bloat", "provider"}
    kinds = {c["expected"]["issue"]["kind"] for c in cases if c["expected"]["issue"]}
    assert kinds == {"blind", "over_par"}


def test_components_always_add_up_to_over_par() -> None:
    for case in _load("ledger_golden.json")["cases"]:
        e = case["expected"]
        if e["components"] and e["over_par"] is not None:
            assert sum(e["components"].values()) == pytest.approx(e["over_par"], abs=1e-9), case["name"]


def test_write_cost_follows_adr_0004() -> None:
    rows = _load("write_cost_table.json")["rows"]
    assert len(rows) == 3 * 2 * 3 * 2
    for r in rows:
        if r["mode"] == "never" or r["existing_cost"]:
            assert not r["writes"]                    # never overwrites, never in "never"
        elif r["paid_basis"] == "billed":
            assert r["writes"] and r["basis"] == "billed"
        elif r["mode"] == "billed_only" or r["sentry_prices_model"]:
            assert not r["writes"]
        else:
            assert r["basis"] == {"host_price": "host_price",
                                  "none": "market_mid_equivalent"}[r["paid_basis"]]


def test_market_headline_is_computed_not_typed() -> None:
    m = _load("market.json")
    demo = m["models"][0]
    assert demo["id"] == m["demo_model"]
    assert demo["endpoints"] == len(demo["venues"])
    assert demo["hosts"] <= demo["endpoints"]
    assert demo["input_spread"] == pytest.approx(demo["input_per_m_max"] / demo["input_per_m_min"])


def test_detector_table_parses_and_fails_loudly() -> None:
    rows = _load("detector.json")["rows"]
    assert rows[0]["scenario"] == "none" and 0 <= rows[0]["fired_final"] <= 0.05
    with pytest.raises(SystemExit, match="header not found"):
        sd.detector("no table here")


@pytest.mark.parametrize("envs", [["pilot"], ["challenge", "offline"], ["staging"]])
def test_source_label_refuses_what_must_not_be_published(envs: list[str]) -> None:
    with pytest.raises(SystemExit):
        sd.source_label(envs)


def test_source_label_names_synthetic_and_real_data() -> None:
    assert sd.source_label(["offline"])["kind"] == "synthetic"
    assert sd.source_label(["wiring-llm"])["kind"] == "synthetic"
    assert sd.source_label(["challenge"])["kind"] == "real"


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def test_demo_holds_only_whitelisted_attributes() -> None:
    demo = _load("demo.json")
    traces = demo["trace_set"]["traces"]
    assert traces, "demo.json has no traces"
    for trace in traces:
        ops = {s["op"] for s in trace["spans"]}
        assert {"gen_ai.invoke_agent", "gen_ai.chat", "gen_ai.execute_tool"} <= ops
        for span in trace["spans"]:
            for key in span["attributes"]:
                assert sd._keep(key), f"{key} is not whitelisted"
    for text in _strings(demo):
        assert "/Users/" not in text and "\\Users\\" not in text and ".local" not in text


def test_demo_never_holds_pilot_runs_and_says_what_it_is() -> None:
    demo = _load("demo.json")
    for part in ("trace_set", "statement_set"):
        source = demo[part]["source"]
        assert source["environment"] not in sd.REFUSED_ENVS
        assert source["kind"] in ("synthetic", "real") and source["label"]
    assert demo["statement_set"]["statements"][0]["text"].startswith("PARLINE STATEMENT")


def test_demo_ci_gate_follows_the_cli_rule() -> None:
    """The site's "run it in CI" shows each pair's exit code: it must be the CLI's own rule,
    exit 3 exactly when the interval's lower bound is above the threshold."""
    from parline.report.cli import EXIT_GATE, EXIT_OK
    statements = _load("demo.json")["statement_set"]["statements"]
    assert statements
    for st in statements:
        gate = st["gate"]
        assert gate["threshold"] == sd.GATE_ABOVE
        failed = gate["lower"] is not None and gate["lower"] > gate["threshold"]
        assert gate["exit"] == (EXIT_GATE if failed else EXIT_OK)
        assert (gate["stderr"] is not None) == failed
    assert {s["gate"]["exit"] for s in statements} == {EXIT_GATE, EXIT_OK}  # both paths exist


def test_gate_rule_matches_the_cli_on_edge_values() -> None:
    assert sd._gate(None)["exit"] == 0
    assert sd._gate(0.15)["exit"] == 0          # strictly above, as in report/cli.py
    assert sd._gate(0.1500001)["exit"] == 3
    assert sd._gate(-0.4)["stderr"] is None


def test_site_cites_only_tests_that_exist() -> None:
    """The "try to break it" panel replays what named tests assert: each one must exist."""
    import re
    src = (sd.ROOT / "site" / "src" / "sections" / "Guarantees.tsx").read_text(encoding="utf-8")
    cited = re.findall(r'"(tests/[\w/]+\.py)::(test_\w+)"', src)
    assert len(cited) >= 6
    for path, name in cited:
        text = (sd.ROOT / path).read_text(encoding="utf-8")
        assert re.search(rf"^def {name}\(", text, re.M), f"{path}::{name} is cited but does not exist"
