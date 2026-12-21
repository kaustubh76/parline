"""Offline GitHub stand-in for tests and the dry-run demo (no network).

Repos that exist return realistic payloads; guessed names return GitHub's real
404 body. Values are placeholders, not live data.
"""

from __future__ import annotations

import json
import re

import httpx

REPOS = {
    "getsentry/sentry-python": ("Sentry SDK for Python", "3.1.0"),
    "vllm-project/vllm": ("A high-throughput and memory-efficient inference engine", "v0.0.0-demo"),
    "oven-sh/bun": ("Incredibly fast JavaScript runtime", "bun-v0.0.0-demo"),
    "astral-sh/uv": ("An extremely fast Python package manager", "0.0.0-demo"),
    "pydantic/pydantic-ai": ("Agent framework for Pydantic", "v0.0.0-demo"),
    "langchain-ai/langgraph": ("Build resilient agents as graphs", "0.0.0-demo"),
}
SEARCH = {"sentry python": "getsentry/sentry-python", "vllm": "vllm-project/vllm",
          "bun": "oven-sh/bun", "uv": "astral-sh/uv", "pydantic ai": "pydantic/pydantic-ai",
          "langgraph": "langchain-ai/langgraph"}
NOT_FOUND = {"message": "Not Found",
             "documentation_url": "https://docs.github.com/rest", "status": "404"}


def _handler(req: httpx.Request) -> httpx.Response:
    p = req.url.path
    if p == "/search/repositories":
        q = req.url.params.get("q", "").lower()
        full = next((v for k, v in SEARCH.items() if k in q), None)
        items = [] if not full else [{"full_name": full, "description": REPOS[full][0],
                                      "stargazers_count": 1000}]
        return httpx.Response(200, json={"total_count": len(items), "items": items})
    if p == "/search/issues":
        return httpx.Response(200, json={"total_count": 1, "items": [
            {"number": 101, "title": "Memory leak in worker", "state": "open",
             "updated_at": "2026-12-01T00:00:00Z"}]})
    m = re.match(r"^/repos/([^/]+)/([^/]+)/(releases/latest|readme)$", p)
    if m:
        full = f"{m.group(1)}/{m.group(2)}"
        if full not in REPOS:
            return httpx.Response(404, json=NOT_FOUND)
        if m.group(3) == "readme":
            return httpx.Response(200, text=f"# {full}\n\n{REPOS[full][0]}\n\n"
                                             "pip install thing==1.4.0\n" + "lorem " * 400)
        return httpx.Response(200, json={"tag_name": REPOS[full][1], "name": REPOS[full][1],
                                         "published_at": "2026-12-10T00:00:00Z",
                                         "html_url": f"https://github.com/{full}/releases"})
    return httpx.Response(404, json=NOT_FOUND)


def transport() -> httpx.MockTransport:
    return httpx.MockTransport(_handler)


def dump(obj) -> str:  # pragma: no cover - debugging helper
    return json.dumps(obj, indent=2)
