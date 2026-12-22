"""GitHub tools (spec 8.3). Each call is one ``gen_ai.execute_tool`` span.

Span contract per call:
    op gen_ai.execute_tool · name "execute_tool {tool}" · gen_ai.tool.name
    gen_ai.tool.call.arguments (JSON) · gen_ai.tool.call.result (≤ 2,000 chars)
    http.response.status_code (always, even on success)
    status error only when the tool raises (v2/v3 behaviour)

Release behaviour from prompts.BEHAVIOUR:
* v1 returns the raw body whatever the status (the hidden-failure case).
* v2/v3 raise ToolError("GitHub 404 for repos/x/y: resolve the repo with search_repos")
  which the agent loop turns into a tool message. Exception: a 404 from
  ``releases/latest`` for a repository that exists (one ``GET /repos/x/y`` decides) means
  "no published release". That is an answer, returned as ``{"no_release": true, ...}`` and
  classified ``ok`` by ``classifiers.no_release_is_ok`` (spec Appendix C question 6).

Rate limits: a token bucket in front of /search/* (≤ 1 call per 2.1 s), and
honour Retry-After / x-ratelimit-reset on 403/429 by sleeping (never by retrying
blindly: the retry pattern is the agent's behaviour we are measuring, not ours).

Concretely: a rate-limited response makes the tool sleep for the time GitHub asks
(capped) and repeat that one request once. Rate limits are infrastructure, not
agent behaviour, and must not leak into the measured paths. The wait is recorded
on the span (``repo_scout.rate_limit_wait_s``) so it stays visible.

For the same reason a request whose connection never opened is repeated (``net.send``:
connect errors only, up to 5 attempts, connect timeout 4 s), and the number of repeats is
recorded on the span (``repo_scout.connect_retries``).
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable
from typing import Any, cast

import httpx
import sentry_sdk

from parline import conventions as C

from . import net
from .classifiers import NO_RELEASE
from .prompts import BEHAVIOUR

GITHUB = "https://api.github.com"
AGENT_NAME = "repo-scout"
RESULT_SPAN_CHARS = 2000            # what the span records
RESULT_MODEL_CHARS = 8000           # hard cap on what the model sees (v1 has no README limit)
MAX_RATE_LIMIT_WAIT_S = 90.0
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
ATTR_OPERATION = "gen_ai.operation.name"
ATTR_WAIT = "repo_scout.rate_limit_wait_s"


class ToolError(Exception):
    """Raised by v2/v3 tools; message is shown to the model."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


class _Pacer:
    """Token bucket with one token: at most one call per ``interval`` seconds, across threads."""

    def __init__(self, interval: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.interval = interval
        self._next = 0.0
        self._lock = threading.Lock()
        self._clock, self._sleep = clock, sleep

    def wait(self) -> float:
        with self._lock:
            now = self._clock()
            delay = max(0.0, self._next - now)
            if delay:
                self._sleep(delay)
            self._next = max(now, self._next) + self.interval
            return delay


def rate_limit_wait(r: httpx.Response, now: float | None = None) -> float | None:
    """Seconds GitHub asks us to wait, or None if this is not a rate-limit response."""
    if r.status_code not in (403, 429):
        return None
    text = r.text.lower()
    if "rate limit" not in text and r.headers.get("x-ratelimit-remaining") != "0":
        return None                         # a real 403 (permissions), not a rate limit
    retry_after = r.headers.get("retry-after")
    if retry_after and retry_after.strip().isdigit():
        return float(retry_after)
    reset = r.headers.get("x-ratelimit-reset")
    if reset and reset.strip().isdigit():
        return max(0.0, float(reset) - (now if now is not None else time.time()))
    return 60.0                             # GitHub's documented default for secondary limits


class GitHubTools:
    def __init__(self, release: str, token: str | None = None,
                 transport: httpx.BaseTransport | None = None,
                 search_interval_s: float = 2.1, *,
                 connect_attempts: int = net.CONNECT_ATTEMPTS,
                 connect_backoff_s: float = net.BACKOFF_S) -> None:
        if release not in BEHAVIOUR:
            raise ValueError(f"unknown release {release!r}")
        self.release = release
        self.behaviour = cast("dict[str, Any]", BEHAVIOUR[release])
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "repo-scout-demo",
                   "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._http = httpx.Client(base_url=GITHUB, headers=headers,
                                  timeout=httpx.Timeout(15.0, connect=4.0),
                                  follow_redirects=True, transport=transport)
        self._connect_attempts, self._connect_backoff_s = connect_attempts, connect_backoff_s
        self.connect_retries = 0             # whole collection: reported at the end
        self._search = _Pacer(search_interval_s)
        self._tools: dict[str, Callable[..., Any]] = {
            "search_repos": self.search_repos, "get_latest_release": self.get_latest_release,
            "get_readme": self.get_readme, "search_issues": self.search_issues}
        self._last_status: int | None = None
        self._waited: float | None = None     # set when a rate-limited request was repeated
        self._retried: int | None = None      # set when a connection had to be reopened

    # ------------------------------------------------------------- schemas
    def schemas(self) -> list[dict[str, Any]]:
        """OpenAI tool schemas. Terse descriptions in v1, explicit ones in v2/v3."""
        terse = bool(self.behaviour["terse_descriptions"])
        s = {"type": "string"}

        def fn(name: str, short: str, full: str, props: dict[str, Any]) -> dict[str, Any]:
            return {"type": "function", "function": {
                "name": name, "description": short if terse else full,
                "parameters": {"type": "object", "properties": props,
                               "required": list(props)}}}

        return [
            fn("search_repos", "Search GitHub repositories.",
               "Search GitHub repositories by keywords. Use it FIRST to resolve the exact "
               "owner/repo of any project the user names; never guess owner names.",
               {"query": s}),
            fn("get_latest_release", "Get latest release.",
               "Latest published release (tag, name, date, url) of owner/repo. The only "
               "authoritative source for 'latest version' questions.",
               {"owner": s, "repo": s}),
            fn("get_readme", "Get README.",
               "README text of owner/repo (may be truncated).", {"owner": s, "repo": s}),
            fn("search_issues", "Search issues.",
               "Search issues and pull requests in owner/repo by keywords; GitHub search "
               "qualifiers such as is:open or is:issue are allowed.",
               {"owner": s, "repo": s, "query": s}),
        ]

    # ------------------------------------------------------------ dispatch
    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Dispatch, inside its own execute_tool span. Returns the string shown to the model."""
        args_json = json.dumps(arguments, sort_keys=True, default=str)
        with sentry_sdk.start_span(name=f"execute_tool {name}", attributes={
            C.IN_OP: C.OP_TOOL, ATTR_OPERATION: "execute_tool", C.IN_AGENT_NAME: AGENT_NAME,
            C.IN_TOOL_NAME: name, C.IN_TOOL_ARGS: args_json,
        }) as span:
            self._last_status, self._waited, self._retried = None, None, None
            try:
                fn = self._tools.get(name)
                if fn is None:
                    raise ToolError("UnknownTool", f"There is no tool named {name!r}.")
                try:
                    result = fn(**arguments)
                except TypeError as exc:
                    raise ToolError("InvalidArguments", f"Bad arguments for {name}: {exc}") from exc
                content = result if isinstance(result, str) else json.dumps(result)
            except ToolError as exc:
                span.status = "error"
                span.set_attribute(C.IN_ERROR_TYPE, exc.kind)
                span.set_attribute(C.IN_STATUS_MESSAGE, str(exc)[:200])
                content = json.dumps({"error": exc.kind, "message": str(exc)})
            except httpx.HTTPError as exc:          # network trouble: infrastructure, labelled
                span.status = "error"
                span.set_attribute(C.IN_ERROR_TYPE, type(exc).__name__)
                content = json.dumps({"error": type(exc).__name__, "message": "GitHub unreachable"})
            if self._last_status is not None:
                span.set_attribute(C.IN_HTTP_STATUS, self._last_status)
            if self._waited is not None:
                span.set_attribute(ATTR_WAIT, round(self._waited, 2))
            if self._retried is not None:
                span.set_attribute(net.ATTR_CONNECT_RETRIES, self._retried)
            span.set_attribute(C.IN_TOOL_RESULT, content[:RESULT_SPAN_CHARS])
        return content[:RESULT_MODEL_CHARS]

    # ---------------------------------------------------------------- http
    def _get(self, path: str, params: dict[str, Any] | None = None, *, search: bool = False,
             accept: str | None = None) -> httpx.Response:
        headers = {"Accept": accept} if accept else None
        for attempt in (1, 2):
            if search:
                self._search.wait()
            r = self._send(lambda: self._http.get(path, params=params, headers=headers))
            wait = rate_limit_wait(r)
            if wait is None or attempt == 2:
                self._last_status = r.status_code
                return r
            wait = min(wait, MAX_RATE_LIMIT_WAIT_S)
            self._waited = (self._waited or 0.0) + wait
            time.sleep(wait)
        raise AssertionError("unreachable")  # pragma: no cover

    def _send(self, request: Callable[[], httpx.Response]) -> httpx.Response:
        """One request through ``net.send``; repeats of an unopened connection are counted."""
        r, retries = net.send(request, attempts=self._connect_attempts,
                              backoff_s=self._connect_backoff_s)
        if retries:
            self._retried = (self._retried or 0) + retries
            self.connect_retries += retries
        return r

    def _exists(self, owner: str, repo: str) -> bool:
        """One ``GET /repos/{o}/{n}``. The span keeps the status of the call the model asked
        for (the release lookup), not of this follow-up."""
        status = self._last_status
        try:
            return self._get(f"/repos/{owner}/{repo}").status_code == 200
        finally:
            self._last_status = status

    def _check(self, r: httpx.Response, what: str) -> None:
        """v2/v3: turn an HTTP error into a ToolError with a hint the model can act on."""
        if not self.behaviour["raise_on_http_error"] or r.status_code < 400:
            return
        if r.status_code == 404:
            raise ToolError("NotFound", f"GitHub 404 for {what}: resolve the exact owner/repo "
                                        "with search_repos before calling this tool.")
        if rate_limit_wait(r) is not None:
            raise ToolError("RateLimited", "GitHub rate limit hit; try again later.")
        if r.status_code in (401, 403):
            raise ToolError("Forbidden", f"GitHub {r.status_code} for {what}.")
        if r.status_code == 422:
            raise ToolError("InvalidQuery", f"GitHub rejected the query for {what}.")
        raise ToolError(f"HTTP{r.status_code}", f"GitHub returned {r.status_code} for {what}.")

    @staticmethod
    def _raw(r: httpx.Response) -> Any:
        """v1: whatever GitHub said, as the model would see it."""
        try:
            return r.json()
        except ValueError:
            return r.text

    @staticmethod
    def _name(value: Any, field: str) -> str:
        s = str(value or "").strip()
        if not _NAME.match(s):
            raise ToolError("InvalidArguments", f"{field} must be a GitHub name, got {s!r}.")
        return s

    # --------------------------------------------------------------- tools
    def search_repos(self, query: str) -> Any:
        r = self._get("/search/repositories", {"q": query, "per_page": 5}, search=True)
        self._check(r, f"repository search {query!r}")
        data = self._raw(r)
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return data
        return [{"full_name": it.get("full_name"),
                 "description": (it.get("description") or "")[:140],
                 "stars": it.get("stargazers_count")} for it in data["items"]]

    def get_latest_release(self, owner: str, repo: str) -> Any:
        o, n = self._name(owner, "owner"), self._name(repo, "repo")
        r = self._get(f"/repos/{o}/{n}/releases/latest")
        if r.status_code == 404 and self.behaviour["raise_on_http_error"] and self._exists(o, n):
            # Same 404 as a missing repo, but this one exists: "no release" is the answer.
            return {"tag_name": None, NO_RELEASE: True,
                    "message": f"{o}/{n} exists but has no published releases."}
        self._check(r, f"the latest release of {o}/{n}")
        data = self._raw(r)
        if not isinstance(data, dict) or "tag_name" not in data:
            return data                         # v1: GitHub's error body goes to the model
        return {"tag_name": data.get("tag_name"), "name": data.get("name"),
                "published_at": data.get("published_at"), "html_url": data.get("html_url")}

    def get_readme(self, owner: str, repo: str) -> Any:
        o, n = self._name(owner, "owner"), self._name(repo, "repo")
        r = self._get(f"/repos/{o}/{n}/readme", accept="application/vnd.github.raw")
        self._check(r, f"the README of {o}/{n}")
        if r.status_code >= 400:
            return self._raw(r)
        limit = self.behaviour["readme_chars"]
        return r.text[:limit] if isinstance(limit, int) else r.text

    def search_issues(self, owner: str, repo: str, query: str) -> Any:
        o, n = self._name(owner, "owner"), self._name(repo, "repo")
        r = self._get("/search/issues", {"q": f"repo:{o}/{n} {query}", "per_page": 5},
                      search=True)
        self._check(r, f"issues in {o}/{n}")
        data = self._raw(r)
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return data
        return [{"number": it.get("number"), "title": it.get("title"), "state": it.get("state"),
                 "updated_at": it.get("updated_at")} for it in data["items"]]

    # ------------------------------------------------------------ grading
    def latest_tag(self, full_name: str) -> str | None:
        """Ground truth for the grader: no span, no pacing concerns (one call per repo)."""
        r = self._send(lambda: self._http.get(f"/repos/{full_name}/releases/latest"))
        if r.status_code != 200:
            return None
        tag = r.json().get("tag_name")
        return str(tag) if tag else None

    def close(self) -> None:
        self._http.close()
