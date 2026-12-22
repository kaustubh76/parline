"""Repo Scout's custom tool classifiers (spec 6.1 rule 1, the escape hatch of ADR-0003).

GitHub answers ``GET /repos/{o}/{n}/releases/latest`` with the same 404 body
(``{"message": "Not Found", "status": "404"}``) for a repository that does not exist and
for one that exists but has never published a release (checked against
``octocat/Hello-World``, 2026-12-22; spec Appendix C question 6). The generic rules can only
call both ``notfound``. The second is an answer ("there is no release"), not a failure.

The tool tells them apart (one ``GET /repos/{o}/{n}`` after the 404, in v2 and v3) and
returns ``{"no_release": true, ...}``; this classifier turns exactly that result into ``ok``
and leaves everything else to the generic rules. v1 returns GitHub's raw body, so its 404s
stay ``notfound``: that is the release's story.
"""

from __future__ import annotations

from collections.abc import Mapping

from parline.config import ToolClassifier

NO_RELEASE = "no_release"


def no_release_is_ok(tool: str, result: object, attrs: Mapping[str, object]) -> str | None:
    """``ok`` for "the repository exists and has no release"; otherwise fall through."""
    if isinstance(result, Mapping) and result.get(NO_RELEASE) is True:
        return "ok"
    return None


CLASSIFIERS: dict[str, ToolClassifier] = {"get_latest_release": no_release_is_ok}
