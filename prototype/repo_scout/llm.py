"""Model backends.

``OpenAICompatible`` talks to any /chat/completions endpoint with tool calling:
Fireworks, Together, Groq, OpenRouter, vLLM, or a local Ollama/llama.cpp
server. It uses httpx directly, so no Sentry auto-instrumentation runs and the
manual gen_ai spans in agent.py are the only ones (no double counting).

``Scripted`` is a deterministic stand-in used by the tests and the offline
demo. It never runs in the real write-up: traces for the post must come from
a real model.
"""

from __future__ import annotations

import json
import os
import random
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx


@dataclass
class Completion:
    message: Dict[str, Any]          # OpenAI-format assistant message
    model: str
    input_tokens: int
    output_tokens: int
    finish_reason: str
    response_id: str = ""


class OpenAICompatible:
    def __init__(self, transport: Optional[httpx.BaseTransport] = None) -> None:
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.model = os.environ["LLM_MODEL"]
        self.provider = os.environ.get("LLM_PROVIDER", "openai-compatible")
        self.http = httpx.Client(timeout=120, transport=transport, headers={
            "Authorization": f"Bearer {os.environ.get('LLM_API_KEY', 'none')}"})

    def complete(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
                 temperature: float = 0.2) -> Completion:
        r = self.http.post(f"{self.base_url}/chat/completions", json={
            "model": self.model, "messages": messages, "tools": tools,
            "tool_choice": "auto", "temperature": temperature, "max_tokens": 700})
        r.raise_for_status()
        d = r.json()
        ch = d["choices"][0]
        u = d.get("usage") or {}
        return Completion(message=ch["message"], model=d.get("model", self.model),
                          input_tokens=u.get("prompt_tokens", 0),
                          output_tokens=u.get("completion_tokens", 0),
                          finish_reason=ch.get("finish_reason") or "stop",
                          response_id=d.get("id", ""))


# --------------------------------------------------------------------- scripted
_GUESSES = {
    "sentry python": [("sentry", "sentry-python"), ("getsentry", "sentry-sdk-python")],
    "vllm": [("vllm", "vllm")],
    "bun": [("bun", "bun"), ("bunjs", "bun")],
    "uv": [("astral", "uv"), ("astral", "uv-python")],
    "pydantic ai": [("pydantic", "pydantic_ai")],
    "langgraph": [("langchain", "langgraph")],
}


@dataclass
class Scripted:
    """A rule-driven fake model that reproduces each release's typical paths."""
    release: str
    seed: int = 0
    model: str = "qwen3.8:27b"
    provider: str = "ollama"
    rng: random.Random = field(init=False)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    def _say(self, text: str, msgs: List[Dict[str, Any]]) -> Completion:
        tin = sum(len(json.dumps(m)) for m in msgs) // 4
        return Completion({"role": "assistant", "content": text}, self.model, tin,
                          len(text) // 4 + 5, "stop", f"scr-{self.rng.randrange(10**8)}")

    def _call(self, name: str, args: Dict[str, Any], msgs: List[Dict[str, Any]]) -> Completion:
        tin = sum(len(json.dumps(m)) for m in msgs) // 4
        cid = f"call_{self.rng.randrange(10**8)}"
        msg = {"role": "assistant", "content": None, "tool_calls": [
            {"id": cid, "type": "function",
             "function": {"name": name, "arguments": json.dumps(args)}}]}
        return Completion(msg, self.model, tin, 30, "tool_calls", f"scr-{self.rng.randrange(10**8)}")

    def complete(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
                 temperature: float = 0.2) -> Completion:
        q = next(m["content"] for m in messages if m["role"] == "user").lower()
        project = next((k for k in _GUESSES if k in q), None) or re.sub(r"\W+", " ", q).strip()[:20]
        done = [(m["name"], m["content"]) for m in messages if m["role"] == "tool"]
        last_ok = [c for n, c in done if "Not Found" not in c and "error" not in c.lower()]
        names = [n for n, _ in done]
        wants_issue = "issue" in q

        def resolved() -> Optional[List[str]]:
            for n, c in done:
                if n == "search_repos" and c.startswith("["):
                    items = json.loads(c)
                    if items:
                        return items[0]["full_name"].split("/")
            return None

        if self.release == "v1":
            guesses = _GUESSES.get(project, [])
            tried = names.count("get_latest_release")
            if not wants_issue and tried < len(guesses) and not last_ok:
                o, r = guesses[tried]
                return self._call("get_latest_release", {"owner": o, "repo": r}, messages)
            if not done or (not last_ok and "search_repos" not in names):
                if self.rng.random() < 0.35 and done:
                    return self._say("The latest release is probably 2.x (I could not confirm it).", messages)
                return self._call("search_repos", {"query": project}, messages)
        else:
            if "search_repos" not in names:
                return self._call("search_repos", {"query": project}, messages)

        rr = resolved()
        if rr is None:
            return self._say("I couldn't find that repository.", messages)
        o, r = rr
        if wants_issue:
            if "search_issues" not in names:
                return self._call("search_issues", {"owner": o, "repo": r, "query": "memory leak"}, messages)
            return self._say(f"Found matching issues in {o}/{r}.", messages)
        if self.release == "v2" and "get_readme" not in names and self.rng.random() < 0.6:
            return self._call("get_readme", {"owner": o, "repo": r}, messages)
        if "get_readme" in names and "get_latest_release" not in names and self.rng.random() < 0.8:
            return self._say(f"According to the README, {o}/{r} is at version 1.4.0.", messages)
        if not any(n == "get_latest_release" and "tag_name" in c for n, c in done):
            return self._call("get_latest_release", {"owner": o, "repo": r}, messages)
        tag = next(json.loads(c)["tag_name"] for n, c in reversed(done)
                   if n == "get_latest_release" and "tag_name" in c)
        return self._say(f"The latest release of {o}/{r} is {tag}.", messages)
