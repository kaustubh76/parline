"""The onboarding's generated Python runs against the real package.

site/test-fixtures/snippets/*.py are written by the site's generator (site/src/lib/snippet.ts;
its own test keeps them current). Each one is executed here with ``sentry_sdk.init`` captured:
the file must parse, construct a Parline whose config is what the onboarding promised, label
a run without error, and write nothing to disk (state stays under out/ only when the app runs).
"""

import ast
import json
from pathlib import Path
from typing import Any

import pytest
import sentry_sdk

from parline import Parline

_DIR = Path(__file__).resolve().parents[2] / "site" / "test-fixtures" / "snippets"
_EXPECTED: dict[str, dict[str, Any]] = json.loads((_DIR / "expected.json").read_text("utf-8"))

pytestmark = pytest.mark.unit


def test_every_fixture_has_an_expectation() -> None:
    assert {p.stem for p in _DIR.glob("*.py")} == set(_EXPECTED)


@pytest.mark.parametrize("name", sorted(_EXPECTED))
def test_generated_setup_runs_and_configures_parline(name: str, tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    source = (_DIR / f"{name}.py").read_text("utf-8")
    expected = _EXPECTED[name]
    ast.parse(source)
    ast.parse(expected["label"])
    ast.parse(expected["billing"])
    assert '"parline.billed_usd"' in expected["billing"] and '"parline.served_by"' in expected["billing"]

    captured: dict[str, Any] = {}
    exits: list[Any] = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SENTRY_DSN", "https://public@o0.ingest.sentry.io/0")
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: captured.update(kw))
    monkeypatch.setattr("atexit.register", exits.append)

    namespace: dict[str, Any] = {"__name__": f"parline_setup_{name}"}
    exec(compile(source, f"{name}.py", "exec"), namespace)
    namespace["run_agent"]("What is the latest release of uv?")
    exec(compile(expected["label"], f"{name}-label.py", "exec"), namespace)

    hook = captured["before_send_span"]
    assert isinstance(hook, Parline)
    assert exits == [hook.flush]
    assert captured["dsn"] == "https://public@o0.ingest.sentry.io/0"
    assert captured["release"] == expected["release"]
    assert captured["environment"] == expected["environment"]
    assert captured["traces_sample_rate"] == 1.0

    cfg = hook.config
    assert cfg.write_cost == expected["write_cost"]
    assert cfg.over_par_issue_ratio == expected["over_par_issue_ratio"]
    assert cfg.blind_spend_issues == expected["blind_spend_issues"]
    assert {k: sorted(v) for k, v in cfg.evidence.items()} == expected["evidence"]
    assert list(tmp_path.iterdir()) == []          # setting up writes nothing
