"""Ground truth for release questions: does the answer cite the repo's real latest tag?

Deterministic string matching, no model (ADR-0003). Used to check Parline's verdicts
against reality in the write-up: a "healthy" run that answered with a stale README
version is exactly the case the ``ungrounded_answer`` motif exists for.

Tags are fetched once per collection (tags move; never hard-code them). Issue
questions are not graded (``None``): "is there an open issue" has no single answer.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from .questions import Question

_VERSION = re.compile(r"\d+(?:\.\d+)+")


def tag_forms(tag: str) -> set[str]:
    """Ways an answer may write a tag: ``v1.2.3``, ``1.2.3``; ``bun-v1.2.3`` → ``1.2.3``."""
    forms = {tag, tag.lstrip("vV")}
    for sep in ("-v", "@", "=="):
        if sep in tag:
            forms.add(tag.rsplit(sep, 1)[-1].lstrip("vV"))
    forms.update(_VERSION.findall(tag))
    return {f for f in forms if f}


def cites(answer: str, tag: str) -> bool:
    for form in sorted(tag_forms(tag), key=len, reverse=True):
        if re.search(rf"(?<![0-9.]){re.escape(form)}(?!\.?[0-9])", answer):
            return True
    return False


class Grader:
    def __init__(self, latest_tag: Callable[[str], str | None], questions: Iterable[Question]):
        repos = {q.expect_repo for q in questions if q.task == "release_lookup"}
        self.truth: dict[str, str | None] = {repo: latest_tag(repo) for repo in sorted(repos)}

    def __call__(self, q: Question, answer: str) -> bool | None:
        if q.task != "release_lookup":
            return None
        tag = self.truth.get(q.expect_repo)
        return None if tag is None else cites(answer, tag)
