"""Offline fixtures: a fake GitHub (httpx.MockTransport) and scripted model plans per release.

Purpose: wiring checks and integration tests. Each release gets a plan that
exercises its expected path shape (spec 8.4):
* v1: guess repo → 200 with {"message":"Not Found"} ×3 → search → release → answer
* v2: search → readme (stale version) → answer        (ungrounded_answer)
* v3: search → release → answer                        (healthy)
plus one crash plan and one budget-exhausted plan.

The fake GitHub serves: two real-looking repos, a Not Found body for anything else,
a 403 secondary-rate-limit body on every 7th search call (deterministic).

Implementation notes:
* The fake serves every repository the question set refers to, each with a
  deterministic "real" tag and an older version written in its README.
* Plans are generated per question by playing each release's policy against
  that fake data, so a v1 guess that happens to be right (``ollama/ollama``)
  succeeds, exactly as it would against the real API.
* Every 7th search returns GitHub's secondary-rate-limit 403 with
  ``Retry-After: 0``, which exercises the tools' wait-and-repeat path.
* ``octocat/Hello-World`` exists but has no published release: ``releases/latest`` is
  the 404 body, ``GET /repos/octocat/Hello-World`` is 200 (as on real GitHub).

Numbers produced from these fixtures are synthetic. Never quote them.
"""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from .llm import ChatResult, LLMError, tool_call
from .questions import QUESTIONS, Question

MODEL = "qwen/qwen3.8-27b"
_NOT_FOUND = {"message": "Not Found",
              "documentation_url": "https://docs.github.com/rest/releases/releases"
                                   "#get-the-latest-release", "status": "404"}
_SECONDARY = {"message": "You have exceeded a secondary rate limit. Please wait a few minutes "
                         "before you try again.",
              "documentation_url": "https://docs.github.com/rest/overview/rate-limits"}


@dataclass(frozen=True)
class FakeRepo:
    full_name: str
    tag: str
    stale: str
    description: str

    @property
    def owner(self) -> str:
        return self.full_name.split("/")[0]

    @property
    def name(self) -> str:
        return self.full_name.split("/")[1]


def _repos() -> dict[str, FakeRepo]:
    repos: dict[str, FakeRepo] = {}
    for k, full in enumerate(sorted({q.expect_repo for q in QUESTIONS})):
        repos[full.lower()] = FakeRepo(full, tag=f"v{1 + k % 3}.{(7 * k) % 10}.{k % 4}",
                                       stale=f"v0.{k + 1}.0",
                                       description=f"The {full.split('/')[1]} project")
    return repos


REPOS = _repos()

#: A repository with no published release, as ``octocat/Hello-World`` is on real GitHub:
#: ``releases/latest`` returns the same 404 body as a missing repository, but
#: ``GET /repos/octocat/Hello-World`` is 200. Kept out of ``REPOS`` so the question set's
#: fixtures (tags, plans) are unchanged.
NO_RELEASE_REPO = FakeRepo("octocat/Hello-World", tag="", stale="",
                           description="My first repository on GitHub!")


def _known(owner: str, repo: str) -> FakeRepo | None:
    key = f"{owner}/{repo}".lower()
    return REPOS.get(key) or (NO_RELEASE_REPO if key == NO_RELEASE_REPO.full_name.lower()
                              else None)


def github_transport() -> httpx.MockTransport:
    searches = itertools.count(1)

    def handler(request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        params = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        if path.startswith("/search/"):
            if next(searches) % 7 == 0:
                return httpx.Response(403, json=_SECONDARY, headers={"Retry-After": "0"})
            if path == "/search/repositories":
                words = [w for w in params.get("q", "").lower().split() if w]
                hits = [r for r in (*REPOS.values(), NO_RELEASE_REPO)
                        if any(w in r.full_name.lower() for w in words)]
                return httpx.Response(200, json={"total_count": len(hits), "items": [
                    {"full_name": r.full_name, "description": r.description,
                     "stargazers_count": 1000 + i} for i, r in enumerate(hits[:5])]})
            if path == "/search/issues":
                q = params.get("q", "")
                repo = q.split()[0].removeprefix("repo:").lower() if q.startswith("repo:") else ""
                if repo not in REPOS:
                    return httpx.Response(422, json={"message": "Validation Failed", "errors": [
                        {"message": "The listed users and repositories cannot be searched",
                         "resource": "Search", "field": "q", "code": "invalid"}]})
                return httpx.Response(200, json={"total_count": 1, "items": [
                    {"number": 4242, "title": f"{q.split(' ', 1)[-1].title()} in long runs",
                     "state": "open", "updated_at": "2026-12-19T08:00:00Z"}]})
        parts = path.strip("/").split("/")
        if len(parts) >= 3 and parts[0] == "repos":
            found = _known(parts[1], parts[2])
            rest = "/".join(parts[3:])
            if found is None:
                return httpx.Response(404, json=_NOT_FOUND)
            if rest == "":
                return httpx.Response(200, json={"full_name": found.full_name,
                                                 "description": found.description})
            if rest == "releases/latest" and found is NO_RELEASE_REPO:
                return httpx.Response(404, json=_NOT_FOUND)
            if rest == "releases/latest":
                return httpx.Response(200, json={
                    "tag_name": found.tag, "name": f"{found.name} {found.tag}",
                    "published_at": "2026-12-18T10:00:00Z",
                    "html_url": f"https://github.com/{found.full_name}/releases/tag/{found.tag}"})
            if rest == "readme":
                version = f"Current version: {found.stale}\n\n" if found.stale else ""
                return httpx.Response(200, text=f"# {found.name}\n\n{found.description}.\n\n"
                                                f"{version}Install ...")
        return httpx.Response(404, json=_NOT_FOUND)

    return httpx.MockTransport(handler)


# ------------------------------------------------------------------- plans
class _Turns:
    """Builds ChatResults with a fixed token table: context grows with every turn."""

    def __init__(self, qid: str) -> None:
        self.qid = qid
        self.items: list[ChatResult | Exception] = []

    def _tokens_in(self) -> int:
        return 900 + 420 * len(self.items)

    def call(self, name: str, **arguments: Any) -> _Turns:
        self.items.append(ChatResult(
            content=None,
            tool_calls=[tool_call(name, arguments, f"call_{self.qid}_{len(self.items)}")],
            finish_reason="tool_calls", tokens_in=self._tokens_in(), tokens_out=46, model=MODEL))
        return self

    def say(self, text: str) -> _Turns:
        self.items.append(ChatResult(content=text, tool_calls=[], finish_reason="stop",
                                     tokens_in=self._tokens_in(), tokens_out=24 + len(text) // 4,
                                     model=MODEL))
        return self

    def crash(self) -> _Turns:
        self.items.append(LLMError("HTTP502", "upstream provider returned 502"))
        return self


def _issue_query(q: Question) -> str:
    return "memory leak" if "leak" in q.qid else "windows support"


def plan_for(release: str, q: Question, index: int) -> list[ChatResult | Exception]:
    """The scripted turns for one run: the release's policy, played against the fake GitHub."""
    repo = REPOS[q.expect_repo.lower()]
    t = _Turns(q.qid)
    special = index % 12 == 11
    if special and release == "v1":                # provider outage mid-run
        return t.call("search_repos", query=repo.name).crash().items
    if special and release == "v2":                # step budget exhausted
        for _ in range(4):
            t.call("search_repos", query=repo.name).call("get_readme", owner=repo.owner,
                                                         repo=repo.name)
        return t.items
    if q.task == "issue_search":
        if release == "v1" and repo.owner != repo.name:
            t.call("search_issues", owner=repo.name, repo=repo.name, query=_issue_query(q))
        t.call("search_repos", query=repo.name)
        t.call("search_issues", owner=repo.owner, repo=repo.name, query=_issue_query(q))
        return t.say(f"Yes: {repo.full_name}#4242 is an open issue about {_issue_query(q)}.").items
    if release == "v1":                            # guess owner/repo before searching
        for guess in (repo.name, f"{repo.name}-dev"):
            t.call("get_latest_release", owner=guess, repo=repo.name)
            if guess == repo.owner:
                return t.say(f"The latest {repo.name} release is {repo.tag}.").items
        t.call("search_repos", query=repo.name)
        t.call("get_latest_release", owner=repo.owner, repo=repo.name)
        return t.say(f"The latest {repo.name} release is {repo.tag}.").items
    t.call("search_repos", query=repo.name)
    if release == "v2":                            # the token-saving README shortcut
        t.call("get_readme", owner=repo.owner, repo=repo.name)
        return t.say(f"According to its README, {repo.name} is at {repo.stale}.").items
    t.call("get_latest_release", owner=repo.owner, repo=repo.name)
    return t.say(f"The latest {repo.name} release is {repo.tag}, published 2026-12-18.").items


def plans() -> dict[str, list[object]]:
    """release → list of Scripted plans (each a list of ChatResult)."""
    return {release: [plan_for(release, q, i) for i, q in enumerate(QUESTIONS)]
            for release in ("v1", "v2", "v3")}


def describe() -> str:
    """Human summary of the fake world, for ``--offline --verbose``."""
    return json.dumps({r.full_name: {"tag": r.tag, "readme_says": r.stale}
                       for r in REPOS.values()}, indent=1)
