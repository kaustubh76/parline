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

import threading
import time
from collections.abc import Callable

import httpx

CONNECT_ATTEMPTS = 5                 # 1 try + 4 repeats: a 30% drop rate → 0.24% still fail
BACKOFF_S = 0.5                      # waits 0.5, 1.0, 1.5, 2.0 s between attempts
ATTR_CONNECT_RETRIES = "repo_scout.connect_retries"
# model calls the provider refused for capacity (HTTP 429) and that were waited out (llm.py)
ATTR_REFUSALS_WAITED = "repo_scout.refusals_waited"
CONNECT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)


class Pacer:
    """Token bucket with one token: at most one call per ``interval`` seconds, across threads.
    GitHub's search limit (tools.py) and OpenRouter's free-model limit (llm.py) use it."""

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
