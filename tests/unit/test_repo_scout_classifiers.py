"""Repo Scout's custom classifier: "no published release" is an answer (Appendix C q6)."""

import pytest

from agents.repo_scout.classifiers import CLASSIFIERS, NO_RELEASE, no_release_is_ok
from parline.path.classify import classify_tool

pytestmark = pytest.mark.unit
NOT_FOUND = '{"message": "Not Found", "status": "404"}'
NO_REL = '{"tag_name": null, "no_release": true, "message": "o/r exists but has no published releases."}'


@pytest.mark.parametrize("result, verdict", [
    ({"tag_name": None, NO_RELEASE: True}, "ok"),
    ({"tag_name": None, NO_RELEASE: "true"}, None),     # only a real boolean counts
    ({"message": "Not Found", "status": "404"}, None),
    ({"tag_name": "v1.0.0"}, None),
    ("no_release", None), (None, None), ([{"no_release": True}], None),
])
def test_only_the_tools_no_release_result_is_claimed(result, verdict):
    assert no_release_is_ok("get_latest_release", result, {}) == verdict


def attrs(result, http=404):
    return {"gen_ai.tool.name": "get_latest_release", "gen_ai.tool.call.result": result,
            "http.response.status_code": http}


def test_wins_over_the_404_status_through_classify_tool():
    assert classify_tool(attrs(NO_REL), "ok", CLASSIFIERS) == "ok"
    assert classify_tool(attrs(NO_REL), "ok", {}) == "notfound"          # without it: a failure


def test_a_real_not_found_still_falls_through_to_the_generic_rules():
    assert classify_tool(attrs(NOT_FOUND), "ok", CLASSIFIERS) == "notfound"
    assert classify_tool(attrs('{"tag_name": "v2.0.0"}', http=200), "ok", CLASSIFIERS) == "ok"


def test_registered_for_get_latest_release_only():
    assert set(CLASSIFIERS) == {"get_latest_release"}
