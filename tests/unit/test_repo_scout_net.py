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


# ------------------------------------------------- free models and HTTP 429 (llm.py)
FREE = "nvidia/nemotron-3.5-lightning:free"
MSG = [{"role": "user", "content": "hi"}]
BUSY = {"error": {"message": "Provider returned error", "code": 429,
                  "metadata": {"raw": f"{FREE} is temporarily rate-limited upstream."}}}
CAP = {"error": {"message": "Rate limit exceeded: free-models-per-day. Add 10 credits to "
                            "unlock 1000 free model requests per day", "code": 429}}


class Clock:
    """A fake monotonic clock that sleeping advances."""

    def __init__(self):
        self.now, self.slept = 100.0, []

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


def scripted_client(monkeypatch, model, replies, *, waits=(5.0, 10.0)):
    """A model client whose POSTs get ``replies`` in order (then 200), on a fake clock."""
    monkeypatch.setenv("LLM_MODEL", model)
    queue, seen = list(replies), []

    def handler(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"data": {"free_model_daily_requests":
                                                      {"used": 7, "limit": 50, "remaining": 43}}})
        return queue.pop(0) if queue else httpx.Response(200, json=COMPLETION)

    clock = Clock()
    llm = OpenAICompatible(httpx.MockTransport(handler), connect_backoff_s=0.0,
                           refusal_waits_s=waits, clock=clock, sleep=clock.sleep)
    return llm, seen, clock


@pytest.mark.parametrize(("model", "free"), [
    (FREE, True), ("openrouter/free", True), ("google/gemma-4-31b-it:FREE", True),
    ("qwen/qwen3.8-27b", False), ("qwen/qwen3.8-27b:batch", False), ("freebie/model", False)])
def test_which_models_are_free(model, free):
    from agents.repo_scout.llm import is_free
    assert is_free(model) is free


def test_free_model_calls_are_spaced_to_twenty_a_minute(llm_env, monkeypatch):
    llm, _, clock = scripted_client(monkeypatch, FREE, [])
    for _ in range(3):
        llm.chat(MSG, [])
    assert clock.slept == [pytest.approx(3.1), pytest.approx(3.1)]   # the first goes at once


def test_a_paid_model_is_not_paced_and_never_reads_the_free_quota(llm_env, monkeypatch):
    llm, seen, clock = scripted_client(monkeypatch, "qwen/qwen3.8-27b", [])
    llm.chat(MSG, [])
    llm.chat(MSG, [])
    assert clock.slept == [] and llm.free_calls_left() is None
    assert [r.method for r in seen] == ["POST", "POST"]


def test_a_429_is_waited_out_then_served_and_counted(llm_env, monkeypatch):
    """Refused for capacity: never served, never billed. Waiting and repeating is safe, and the
    run gets the answer rather than a crash the agent did not cause."""
    llm, seen, clock = scripted_client(monkeypatch, "qwen/qwen3.8-27b",
                                       [httpx.Response(429, json=BUSY)])
    r = llm.chat(MSG, [])
    assert (r.content, r.refusals_waited, llm.refusals_waited) == ("v1.2.3", 1, 1)
    assert clock.slept == [5.0] and llm.refusal_wait_s == 5.0 and len(seen) == 2


def test_the_providers_retry_after_is_honoured_and_capped(llm_env, monkeypatch):
    llm, _, clock = scripted_client(monkeypatch, "qwen/qwen3.8-27b", [
        httpx.Response(429, json=BUSY, headers={"Retry-After": "7"}),
        httpx.Response(429, json=BUSY, headers={"Retry-After": "3600"})])
    llm.chat(MSG, [])
    assert clock.slept == [7.0, 120.0]


def test_a_429_that_outlasts_the_waits_is_the_calls_error(llm_env, monkeypatch):
    llm, seen, clock = scripted_client(monkeypatch, "qwen/qwen3.8-27b",
                                       [httpx.Response(429, json=BUSY)] * 3)
    with pytest.raises(LLMError) as e:
        llm.chat(MSG, [])
    assert e.value.kind == "HTTP429" and "still refused after 2 waits" in str(e.value)
    assert clock.slept == [5.0, 10.0] and len(seen) == 3


def test_the_daily_free_cap_is_not_waited_out(llm_env, monkeypatch):
    """It lasts until 00:00 UTC: minutes of waiting would only delay the stop."""
    llm, seen, clock = scripted_client(monkeypatch, FREE, [httpx.Response(429, json=CAP)])
    with pytest.raises(LLMError) as e:
        llm.chat(MSG, [])
    assert e.value.kind == "HTTP429" and "used up" in str(e.value)
    assert clock.slept == [] and len(seen) == 1


def test_other_error_statuses_are_still_not_repeated(llm_env, monkeypatch):
    llm, seen, _ = scripted_client(monkeypatch, FREE, [httpx.Response(500, text="boom")])
    with pytest.raises(LLMError) as e:
        llm.chat(MSG, [])
    assert e.value.kind == "HTTP500" and len(seen) == 1


def test_free_calls_left_reads_the_key(llm_env, monkeypatch):
    llm, seen, _ = scripted_client(monkeypatch, FREE, [])
    assert llm.free_calls_left() == 43
    assert (seen[0].method, seen[0].url.path) == ("GET", "/api/v1/key")


@pytest.mark.parametrize("reply", [
    httpx.Response(401, json={"error": "no"}), httpx.Response(200, text="not json"),
    httpx.Response(200, json=[1, 2]), httpx.Response(200, json={"data": {}}),
    httpx.Response(200, json={"data": {"free_model_daily_requests": {"remaining": True}}})])
def test_free_calls_left_is_none_when_it_cannot_be_read(llm_env, monkeypatch, reply):
    monkeypatch.setenv("LLM_MODEL", FREE)
    llm = OpenAICompatible(httpx.MockTransport(lambda request: reply))
    assert llm.free_calls_left() is None


def test_free_calls_left_needs_openrouter(llm_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai-compatible")
    llm, seen, _ = scripted_client(monkeypatch, FREE, [])
    assert llm.free_calls_left() is None and seen == []
