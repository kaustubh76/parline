"""Connection-level retries for Repo Scout's two HTTP clients (GitHub and the model provider).

Only a connection that never opened is repeated: ``httpx.ConnectError`` and
``httpx.ConnectTimeout``. Such a request never reached the server, so repeating it can't
double-bill a model call or change what the agent did. It is infrastructure, like the
rate-limit wait in ``tools.py``, and must not show up as the agent's failure in the measured
paths (spec 14.6). Everything else is passed through unchanged: a read timeout (the server
may have acted on the request), an HTTP error status, a malformed body.

Measured on 2026-12-22 from the collection machine: 20–30% of TCP connections to
``api.github.com`` never opened, while DNS answered in milliseconds and OpenRouter
connected every time. Without this, those drops would become tool failures and blind spend.

Every retry is counted and written to the span (``repo_scout.connect_retries``), so the
trouble stays visible and labelled rather than hidden.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx

CONNECT_ATTEMPTS = 5                 # 1 try + 4 repeats: a 30% drop rate → 0.24% still fail
BACKOFF_S = 0.5                      # waits 0.5, 1.0, 1.5, 2.0 s between attempts
ATTR_CONNECT_RETRIES = "repo_scout.connect_retries"
CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)


def send(request: Callable[[], httpx.Response], *, attempts: int = CONNECT_ATTEMPTS,
         backoff_s: float = BACKOFF_S,
         sleep: Callable[[float], None] = time.sleep) -> tuple[httpx.Response, int]:
    """``request()``, repeated while its connection fails to open. Returns the response and
    the number of repeats; re-raises the last connection error after ``attempts`` tries."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    for retries in range(attempts):
        try:
            return request(), retries
        except CONNECT_ERRORS:
            if retries == attempts - 1:
                raise
            sleep(backoff_s * (retries + 1))
    raise AssertionError("unreachable")  # pragma: no cover
