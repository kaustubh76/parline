"""Repo Scout's custom tool classifiers (spec 6.1 rule 1, the escape hatch of ADR-0003).

Two tools can answer a question correctly with "nothing", which the generic rules can only
call a failure:

* ``get_latest_release``. GitHub answers ``GET /repos/{o}/{n}/releases/latest`` with the
  same 404 body (``{"message": "Not Found", "status": "404"}``) for a repository that does
  not exist and for one that exists but has never published a release (checked against
  ``octocat/Hello-World``, 2026-12-22; spec Appendix C question 6). The tool tells them apart
  (one ``GET /repos/{o}/{n}`` after the 404, in v2 and v3) and returns
  ``{"no_release": true, ...}``; that result is ``ok``. v1 returns GitHub's raw body, so its
  404s stay ``notfound``: that is the release's story.
* ``search_issues``. "Is there an open issue about X?" is answered "no" by a search GitHub
  ran and matched nothing (HTTP 200, ``items: []``). Rule 6 calls that ``empty``, and since
  ``search_issues`` is evidence, the answer would count as ungrounded (blind spend). A search
  GitHub refused (a repo that does not exist is a 422) never returns a list, so it still
  falls through to the generic rules.

Everything else falls through to the generic rules.
"""

from __future__ import annotations

from collections.abc import Mapping

from parline import conventions as C
from parline.config import ToolClassifier

NO_RELEASE = "no_release"


def no_release_is_ok(tool: str, result: object, attrs: Mapping[str, object]) -> str | None:
    """``ok`` for "the repository exists and has no release"; otherwise fall through."""
    if isinstance(result, Mapping) and result.get(NO_RELEASE) is True:
        return "ok"
    return None


def no_matches_is_ok(tool: str, result: object, attrs: Mapping[str, object]) -> str | None:
    """``ok`` for an issue search GitHub ran and matched nothing; otherwise fall through."""
    if not (isinstance(result, list) and not result):
        return None
    status = attrs.get(C.IN_HTTP_STATUS)
    if status is not None and str(status).strip() != "200":
        return None                    # never claim a search GitHub did not answer
    return "ok"


CLASSIFIERS: dict[str, ToolClassifier] = {"get_latest_release": no_release_is_ok,
                                          "search_issues": no_matches_is_ok}
