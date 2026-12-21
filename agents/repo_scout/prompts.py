"""System prompts per release (spec 8.4). Verbatim: do not edit after data collection starts.

Changing a prompt after runs exist breaks the release comparison. If you must,
bump to a new release name (v4) instead.
"""

from __future__ import annotations

BASE = (
    "You are Repo Scout. Answer questions about open-source GitHub projects using "
    "the tools. Be concise and give the version and date when asked about releases."
)

V2_RULES = (
    " Always resolve the exact owner/repo with search_repos before calling any other "
    "tool. To save tokens and API calls, prefer get_readme: if the README already "
    "states the current version, answer from it instead of calling more tools."
)

V3_RULES = (
    " Always resolve the exact owner/repo with search_repos before calling any other "
    "tool. For questions about the latest version or release, the answer MUST come "
    "from get_latest_release. Version numbers in READMEs are often stale; never use "
    "them as the answer. If a tool fails, say what you could not verify instead of "
    "guessing."
)

PROMPTS = {
    "v1": BASE,
    "v2": BASE + V2_RULES,
    "v3": BASE + V3_RULES,
}

# Release behaviour switches read by tools.py (spec 8.4 table).
BEHAVIOUR = {
    "v1": {"raise_on_http_error": False, "readme_chars": None, "terse_descriptions": True},
    "v2": {"raise_on_http_error": True, "readme_chars": 1500, "terse_descriptions": False},
    "v3": {"raise_on_http_error": True, "readme_chars": 1500, "terse_descriptions": False},
}

EVIDENCE_TOOLS = frozenset({"get_latest_release", "search_issues"})


def prompt_for(release: str) -> str:
    try:
        return PROMPTS[release]
    except KeyError:
        known = sorted(PROMPTS)
        raise ValueError(f"unknown release {release!r}; expected one of {known}") from None
