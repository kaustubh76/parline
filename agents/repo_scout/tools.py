"""GitHub tools (spec 8.3). Each call is one ``gen_ai.execute_tool`` span.

Span contract per call:
    op gen_ai.execute_tool · name "execute_tool {tool}" · gen_ai.tool.name
    gen_ai.tool.call.arguments (JSON) · gen_ai.tool.call.result (≤ 2,000 chars)
    http.response.status_code (always, even on success)
    status error only when the tool raises (v2/v3 behaviour)

Release behaviour from prompts.BEHAVIOUR:
* v1 returns the raw body whatever the status (the hidden-failure case).
* v2/v3 raise ToolError("GitHub 404 for repos/x/y: resolve the repo with search_repos")
  which the agent loop turns into a tool message.

Rate limits: a token bucket in front of /search/* (≤ 1 call per 2.1 s), and
honour Retry-After / x-ratelimit-reset on 403/429 by sleeping (never by retrying
blindly: the retry pattern is the agent's behaviour we are measuring, not ours).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx


class ToolError(Exception):
    """Raised by v2/v3 tools; message is shown to the model."""


class GitHubTools:
    def __init__(self, release: str, token: str | None = None,
                 transport: httpx.BaseTransport | None = None,
                 search_interval_s: float = 2.1) -> None:
        raise NotImplementedError

    def schemas(self) -> list[dict[str, Any]]:
        """OpenAI tool schemas. Terse descriptions in v1, explicit ones in v2/v3."""
        raise NotImplementedError

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        """Dispatch, inside its own execute_tool span. Returns the string shown to the model."""
        raise NotImplementedError

    # individual tools ---------------------------------------------------
    def search_repos(self, query: str) -> Any: raise NotImplementedError
    def get_latest_release(self, owner: str, repo: str) -> Any: raise NotImplementedError
    def get_readme(self, owner: str, repo: str) -> Any: raise NotImplementedError
    def search_issues(self, owner: str, repo: str, query: str) -> Any: raise NotImplementedError


ToolFn = Callable[..., Any]
