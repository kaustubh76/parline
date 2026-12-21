"""Repo Scout tools: thin wrappers over the public GitHub REST API.

``RELEASE`` selects the tool behaviour of each agent version:

* v1 - naive: returns ``resp.json()`` whatever the status. A guessed repo name
  comes back as ``{"message": "Not Found"}``, which the model sees as a normal
  result and the tool span reports as a success (Seer's "mostly blank GitHub
  error" bug).
* v2 and v3 - errors are raised, so the tool span is marked as failed, and the
  message carries a hint the model can act on.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional

import httpx

GITHUB = "https://api.github.com"


class ToolError(Exception):
    """Raised by v2/v3 tools. ``kind`` becomes the span's error.type."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class GitHub:
    def __init__(self, transport: Optional[httpx.BaseTransport] = None) -> None:
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "repo-scout"}
        tok = os.environ.get("GITHUB_TOKEN")
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        self.http = httpx.Client(base_url=GITHUB, headers=headers, timeout=15,
                                 follow_redirects=True, transport=transport)

    def get(self, path: str, **params: Any) -> httpx.Response:
        return self.http.get(path, params=params or None)


def _raise_for(resp: httpx.Response, what: str) -> None:
    if resp.status_code < 400:
        return
    if resp.status_code == 404:
        raise ToolError("NotFound", f"{what} not found. Resolve the exact owner/repo with "
                                    "search_repos before calling this tool.")
    if resp.status_code in (403, 429) and "rate limit" in resp.text.lower():
        raise ToolError("RateLimited", "GitHub rate limit hit; set GITHUB_TOKEN or wait.")
    raise ToolError(f"HTTP{resp.status_code}", f"GitHub returned {resp.status_code} for {what}")


def make_tools(gh: GitHub, release: str) -> Dict[str, Callable[..., Any]]:
    strict = release != "v1"
    readme_limit = 1500 if release == "v2" else 6000

    def search_repos(query: str) -> List[Dict[str, Any]]:
        r = gh.get("/search/repositories", q=query, per_page=5)
        if strict:
            _raise_for(r, f"search '{query}'")
        data = r.json()
        if not isinstance(data, dict) or "items" not in data:
            return data
        return [{"full_name": it["full_name"], "description": (it.get("description") or "")[:140],
                 "stars": it.get("stargazers_count")} for it in data["items"]]

    def get_latest_release(owner: str, repo: str) -> Dict[str, Any]:
        r = gh.get(f"/repos/{owner}/{repo}/releases/latest")
        if strict:
            _raise_for(r, f"latest release of {owner}/{repo}")
        d = r.json()
        if "tag_name" not in d:
            return d  # v1: the raw error body goes straight to the model
        return {"tag_name": d["tag_name"], "name": d.get("name"),
                "published_at": d.get("published_at"), "html_url": d.get("html_url")}

    def get_readme(owner: str, repo: str) -> str:
        r = gh.http.get(f"/repos/{owner}/{repo}/readme",
                        headers={"Accept": "application/vnd.github.raw"})
        if strict:
            _raise_for(r, f"README of {owner}/{repo}")
        return r.text[:readme_limit]

    def search_issues(owner: str, repo: str, query: str) -> List[Dict[str, Any]]:
        r = gh.get("/search/issues", q=f"repo:{owner}/{repo} {query}", per_page=5)
        if strict:
            _raise_for(r, f"issues in {owner}/{repo}")
        data = r.json()
        if not isinstance(data, dict) or "items" not in data:
            return data
        return [{"number": it["number"], "title": it["title"], "state": it["state"],
                 "updated_at": it.get("updated_at")} for it in data["items"]]

    return {"search_repos": search_repos, "get_latest_release": get_latest_release,
            "get_readme": get_readme, "search_issues": search_issues}


def tool_specs(release: str) -> List[Dict[str, Any]]:
    """OpenAI-style tool definitions. v1 descriptions are deliberately terse."""
    terse = release == "v1"

    def fn(name: str, desc_terse: str, desc_full: str, props: Dict[str, Any]) -> Dict[str, Any]:
        return {"type": "function", "function": {
            "name": name, "description": desc_terse if terse else desc_full,
            "parameters": {"type": "object", "properties": props, "required": list(props)}}}

    s = {"type": "string"}
    return [
        fn("search_repos", "Search GitHub repositories.",
           "Search GitHub repositories. Use this FIRST to resolve the exact owner/repo "
           "for any project the user names; never guess owner names.", {"query": s}),
        fn("get_latest_release", "Get latest release.",
           "Latest published release (tag, date, url) of owner/repo. This is the only "
           "authoritative source for 'latest version' questions.", {"owner": s, "repo": s}),
        fn("get_readme", "Get README.",
           "README text of owner/repo (may be truncated).", {"owner": s, "repo": s}),
        fn("search_issues", "Search issues.",
           "Search issues and PRs in owner/repo.", {"owner": s, "repo": s, "query": s}),
    ]
