"""The contract tests. These pass on day one and must keep passing.

They keep conventions.py, config.py and the spec in step, so a renamed
attribute cannot silently break saved Explore queries and dashboards.
"""

import os
import re

import pytest

import parline.conventions as C
from parline.config import ParlineConfig

pytestmark = pytest.mark.unit
SPEC = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "PARLINE_BUILD_SPEC.md")


def _attr_names():
    return {v for k, v in vars(C).items()
            if isinstance(v, str) and v.startswith("parline.") and not k.startswith("_")
            and not v.endswith(".")}


def test_every_output_attribute_is_documented_in_the_spec():
    spec = open(SPEC, encoding="utf-8").read()
    # The spec abbreviates conversation totals as `parline.conversation.spend`, `.runs`, ...
    spec = spec.replace("`.runs`", "`parline.conversation.runs`") \
               .replace("`.blind_spend`", "`parline.conversation.blind_spend`") \
               .replace("`.over_par`", "`parline.conversation.over_par`")
    missing = sorted(a for a in _attr_names() if a not in spec
                     and a not in {"parline.kind", "parline.driver", "parline.baseline"})
    assert not missing, f"undocumented attributes: {missing}"


def test_every_spec_attribute_has_a_constant():
    spec = open(SPEC, encoding="utf-8").read()
    in_spec = set(re.findall(r"`(parline\.[a-z_.]*[a-z_])`", spec))
    known = _attr_names() | {C.component_attr(c) for c in C.COMPONENTS}
    unknown = sorted(in_spec - known - {"parline.task"} - {"parline.c.failure", "parline.c.provider"})
    assert not unknown, f"spec names without a constant: {unknown}"


def test_component_attrs():
    assert [C.component_attr(c) for c in C.COMPONENTS] == [
        "parline.c.failure", "parline.c.waste", "parline.c.detour", "parline.c.bloat", "parline.c.provider"]
    with pytest.raises(ValueError):
        C.component_attr("tax")


def test_vocabularies_are_disjoint_and_complete():
    assert set(C.BROKEN_MOTIFS).isdisjoint(C.DEGRADED_MOTIFS)
    assert "ok" not in C.FAILED_OUTCOMES and len(C.OUTCOMES) == 8
    assert C.RUN_VERDICTS == ("on_par", "over_par", "far_over_par", "blind", "no_par_yet", "unpriced")


def test_defaults_match_spec_section_7():
    c = ParlineConfig()
    assert c.write_cost == "billed_only"
    assert c.over_par_issue_ratio == 2.0 and c.on_par_ratio == 1.25
    assert c.path_issues is False and c.blind_spend_issues is True
    assert c.par.min_runs == 5 and c.par.window == 200 and c.par.bootstrap == 400
    assert c.regression.confirm_runs == 30 and c.regression.check_every == 10
    assert c.regression.min_rise == 0.15 and c.regression.bootstrap == 600
    assert c.feed.live is False and c.feed.ttl_s == 3600
    assert c.task_attr == C.A_TASK


def test_for_tests_moves_every_path(tmp_path):
    c = ParlineConfig().for_tests(str(tmp_path))
    for p in (c.local_log, c.par.path, c.regression.path):
        assert p.startswith(str(tmp_path))
    assert c.feed.cache_path is None
