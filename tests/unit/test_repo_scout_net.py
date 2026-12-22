"""Connection-level retries (agents/repo_scout/net.py): only a connection that never opened
is repeated, and every repeat is counted."""

import httpx
import pytest

from agents.repo_scout import net
from agents.repo_scout.llm import LLMError, OpenAICompatible

pytestmark = pytest.mark.unit
REQ = httpx.Request("GET", "https://api.github.com/rate_limit")


class Flaky:
    """Fails with the given exceptions in order, then returns 200."""

    def __init__(self, *errors):
        self.errors, self.calls = list(errors), 0

    def __call__(self):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return httpx.Response(200, request=REQ)


def run(flaky, attempts=5):
    slept = []
    r, retries = net.send(flaky, attempts=attempts, backoff_s=0.5, sleep=slept.append)
    return r, retries, slept


def test_a_working_connection_is_sent_once():
    r, retries, slept = run(Flaky())
    assert (r.status_code, retries, slept) == (200, 0, [])


def test_unopened_connections_are_repeated_and_counted():
    flaky = Flaky(httpx.ConnectTimeout("no SYN-ACK", request=REQ), httpx.ConnectError("reset", request=REQ))
    r, retries, slept = run(flaky)
    assert (r.status_code, retries, flaky.calls) == (200, 2, 3)
    assert slept == [0.5, 1.0]                                  # linear backoff


def test_gives_up_after_the_last_attempt_and_reraises():
    flaky = Flaky(*[httpx.ConnectTimeout("down", request=REQ) for _ in range(3)])
    with pytest.raises(httpx.ConnectTimeout):
        run(flaky, attempts=3)
    assert flaky.calls == 3


@pytest.mark.parametrize("error", [
    httpx.ReadTimeout("the server may have acted", request=REQ),
    httpx.RemoteProtocolError("dropped mid-response", request=REQ),
])
def test_anything_after_the_connection_opened_is_not_repeated(error):
    flaky = Flaky(error)
    with pytest.raises(type(error)):
        run(flaky)
    assert flaky.calls == 1


def test_an_http_error_status_is_a_response_not_a_retry():
    r, retries, _ = run(lambda: httpx.Response(500, request=REQ))
    assert (r.status_code, retries) == (500, 0)


def test_attempts_must_be_positive():
    with pytest.raises(ValueError):
        net.send(Flaky(), attempts=0)


# ----------------------------------------------------------------- model client
COMPLETION = {"id": "gen-1", "model": "qwen/qwen3.8-27b", "provider": "River",
              "choices": [{"message": {"content": "v1.2.3"}, "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 10, "completion_tokens": 2, "cost": 0.00001}}


@pytest.fixture
def llm_env(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://openrouter.test/api/v1")
    monkeypatch.setenv("LLM_MODEL", "qwen/qwen3.8-27b")
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("LLM_API_KEY", "sk-test")


def client(*errors, attempts=5):
    queue = list(errors)
    posts = []

    def handler(request):
        posts.append(request)
        if queue:
            raise queue.pop(0)
        return httpx.Response(200, json=COMPLETION)

    llm = OpenAICompatible(httpx.MockTransport(handler), connect_attempts=attempts,
                           connect_backoff_s=0.0)
    return llm, posts


def test_model_client_survives_an_unopened_connection(llm_env):
    llm, posts = client(httpx.ConnectTimeout("no SYN-ACK", request=REQ))
    r = llm.chat([{"role": "user", "content": "hi"}], [])
    assert (r.connect_retries, llm.connect_retries, len(posts)) == (1, 1, 2)
    assert (r.content, r.billed_usd, r.served_by) == ("v1.2.3", 0.00001, "River")


def test_model_client_never_repeats_a_read_timeout(llm_env):
    llm, posts = client(httpx.ReadTimeout("slow model", request=REQ))
    with pytest.raises(LLMError) as e:
        llm.chat([{"role": "user", "content": "hi"}], [])
    assert e.value.kind == "ReadTimeout" and len(posts) == 1   # a POST that may be billed: once
