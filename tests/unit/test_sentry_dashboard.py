"""tools/sentry_dashboard.py: widget queries and the stored-dashboard check (no CLI)."""

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from parline import conventions as C

pytestmark = pytest.mark.unit
_tools = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(_tools))                       # sentry_dashboard imports sentry_check
_spec = importlib.util.spec_from_file_location("sentry_dashboard", _tools / "sentry_dashboard.py")
sd = importlib.util.module_from_spec(_spec)
sys.modules["sentry_dashboard"] = sd
_spec.loader.exec_module(sd)

NUMERIC = {C.A_EFFICIENCY, C.A_COST_ACTUAL, C.A_PAR, *(C.component_attr(c) for c in C.COMPONENTS)}


def test_every_numeric_parline_field_is_queried_in_typed_form():
    for w in sd.WIDGETS:
        for q in w.queries:
            for attr in re.findall(r"\((?:tags\[)?(parline\.[a-z_.]+)", q):
                assert attr in NUMERIC, (w.title, q)
                assert f"tags[{attr},number]" in q, (w.title, q)


def test_spec_section_13_widgets_are_all_present():
    titles = " | ".join(w.title for w in sd.WIDGETS)
    for needed in ("Spend per run vs par", "Over par by cause", "Run verdicts",
                   "Blind spend", "Hidden tool failures", "Efficiency by release"):
        assert needed in titles


def test_rows_fill_the_six_column_grid():
    assert sum(w.width * w.height for w in sd.WIDGETS) % 6 == 0


def stored(**over):
    return {"projects": [7], "environment": ["challenge"],
            "widgets": [{}] * len(sd.WIDGETS), **over}


def test_problems_in_accepts_a_correct_dashboard():
    assert sd.problems_in(stored(), 7, "challenge") == []
    assert sd.problems_in(stored(environment=[]), 7, None) == []   # environment not asked


@pytest.mark.parametrize("over, fragment", [
    ({"projects": []}, "projects"),
    ({"projects": [7, 8]}, "projects"),
    ({"environment": []}, "environment"),
    ({"environment": ["pilot"]}, "environment"),
    ({"widgets": [{}]}, "1 widgets"),
    ({"widgets": None}, "0 widgets"),
])
def test_problems_in_names_each_defect(over, fragment):
    problems = sd.problems_in(stored(**over), 7, "challenge")
    assert len(problems) == 1 and fragment in problems[0]
