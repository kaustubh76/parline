"""The fixed question set (spec 8.5). 12 questions, two task classes.

Release questions use the project's *common* name, never owner/repo, so the v1
agent has to resolve or guess. ``expect_repo`` is for grading only; the agent
never sees it. The grader checks the answer cites the repo's real latest tag,
fetched once at the start of a collection run (tags move; never hard-code them).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Task = Literal["release_lookup", "issue_search"]


@dataclass(frozen=True)
class Question:
    qid: str
    task: Task
    text: str
    expect_repo: str


QUESTIONS: list[Question] = [
    Question("rl-sentry", "release_lookup", "What is the latest release of the Sentry Python SDK?", "getsentry/sentry-python"),
    Question("rl-vllm", "release_lookup", "What is the newest vLLM release?", "vllm-project/vllm"),
    Question("rl-bun", "release_lookup", "What is the latest Bun version?", "oven-sh/bun"),
    Question("rl-uv", "release_lookup", "What is the current uv release (Astral's package manager)?", "astral-sh/uv"),
    Question("rl-pydantic-ai", "release_lookup", "What is the latest Pydantic AI version?", "pydantic/pydantic-ai"),
    Question("rl-langgraph", "release_lookup", "What is the most recent LangGraph release?", "langchain-ai/langgraph"),
    Question("rl-ollama", "release_lookup", "What is the latest Ollama release?", "ollama/ollama"),
    Question("rl-llamacpp", "release_lookup", "What is the latest llama.cpp release?", "ggml-org/llama.cpp"),
    Question("rl-ruff", "release_lookup", "What is the latest Ruff release?", "astral-sh/ruff"),
    Question("is-vllm-leak", "issue_search", "Is there an open issue about a memory leak in vLLM?", "vllm-project/vllm"),
    Question("is-bun-leak", "issue_search", "Is there an open issue about a memory leak in Bun?", "oven-sh/bun"),
    Question("is-uv-windows", "issue_search", "Is there an open issue about Windows support in uv?", "astral-sh/uv"),
]


def schedule(runs: int, offset: int = 0) -> list[Question]:
    """Round-robin over QUESTIONS so every release sees the same mix (spec 14).
    ``offset`` lets an interrupted collection resume without skewing the mix."""
    n = len(QUESTIONS)
    return [QUESTIONS[(offset + i) % n] for i in range(runs)]
