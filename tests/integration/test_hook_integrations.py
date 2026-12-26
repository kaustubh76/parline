"""Whole runs in the shapes Sentry's AI integrations write, through the hook.

Model spans here carry the reply in ``gen_ai.response.text`` / ``gen_ai.response.tool_calls``
(OpenAI, OpenAI Agents SDK, LangChain, LiteLLM, Google GenAI), not in
``gen_ai.output.messages``. Values are the RECORDED ones from tests/unit/test_reply_shapes.py.
"""

import pytest
import sentry_sdk

from parline import Parline
from tests.conftest import agent_span, chat_span, run_spans, span, tool_span
from tests.unit.test_reply_shapes import (
    AGENTS_HANDOFF,
    AGENTS_TOOLCALL,
    OPENAI_TEXT,
    OPENAI_TOOLCALL,
)

pytestmark = pytest.mark.integration
MODEL = "qwen/qwen3.8-27b"


def model(**reply):
    """A model span as the integrations write it: no output messages, no finish reason."""
    a = {"gen_ai.request.model": MODEL, "gen_ai.response.model": MODEL,
         "gen_ai.provider.name": "openai",            # what the OpenAI integration always says
         "gen_ai.usage.input_tokens": 1200, "gen_ai.usage.output_tokens": 80}
    a.update({f"gen_ai.response.{k}": v for k, v in reply.items()})
    return span("gen_ai.chat", f"chat {MODEL}", a)


def agent(name, final=None, task="release"):
    s = agent_span(name, task)
    if final is not None:
        s["attributes"]["gen_ai.response.text"] = final
    return s


def release_tool():
    return tool_span("get_latest_release", {"repo": "psf/requests"}, {"tag_name": "v2.32.3"})


def deliver(hook, spans):
    return [hook(s, {}) for s in spans]


def last(hook):
    return hook.runs[-1]


def test_handoff_is_its_own_ending_not_a_spent_budget(cfg):
    hook = Parline(cfg)
    out = deliver(hook, run_spans([model(tool_calls=AGENTS_HANDOFF)], agent("triage", "None")))
    a = out[-1]["attributes"]
    assert a["parline.path.signature"] == "=>handoff"
    assert a["parline.path.verdict"] == "healthy"
    assert a["parline.verdict"] == "no_par_yet"
    assert last(hook).dominant == "none"


def test_router_agents_learn_par_from_clean_handoffs(cfg):
    hook = Parline(cfg)
    for _ in range(6):
        a = deliver(hook, run_spans([model(tool_calls=AGENTS_HANDOFF)],
                                    agent("triage", "None")))[-1]["attributes"]
    assert a["parline.par.provisional"] is False
    assert a["parline.verdict"] == "on_par"


def test_empty_final_output_on_the_agent_span_means_silent(cfg):
    """OpenAI Agents SDK: the last model span records nothing, the agent span records ''."""
    hook = Parline(cfg)
    a = deliver(hook, run_spans([model(tool_calls=AGENTS_TOOLCALL), release_tool(), model()],
                                agent("scout", "")))[-1]["attributes"]
    assert a["parline.path.signature"].endswith("=>silent")
    assert a["parline.path.verdict"] == "broken"
    assert a["parline.verdict"] == "blind"


def test_a_recorded_reply_is_never_second_guessed(cfg):
    hook = Parline(cfg)
    a = deliver(hook, run_spans([chat_span(text="v2.32.3")], agent("scout", "")))[-1]["attributes"]
    assert a["parline.path.signature"] == "=>answer"
    a = deliver(hook, run_spans([model(text=OPENAI_TEXT)], agent("scout", "")))[-1]["attributes"]
    assert a["parline.path.signature"] == "=>answer"


def test_output_collection_off_changes_nothing(cfg):
    """No reply anywhere (data_collection gen_ai outputs off): absence is not failure."""
    hook = Parline(cfg)
    a = deliver(hook, run_spans([model(), release_tool(), model()], agent("scout")))[-1]["attributes"]
    assert a["parline.path.signature"] == "get_latest_release:ok > =>answer"
    assert a["parline.path.verdict"] == "healthy"


def test_openai_dumped_message_asking_for_a_tool_ends_in_budget(cfg):
    hook = Parline(cfg)
    a = deliver(hook, run_spans([model(text=OPENAI_TOOLCALL), release_tool(),
                                 model(text=OPENAI_TOOLCALL)], agent("scout")))[-1]["attributes"]
    assert a["parline.path.signature"].endswith("=>budget")
    assert a["parline.verdict"] == "blind"


def test_issues_follow_the_ending(cfg, sentry_capture):
    transport, init = sentry_capture
    hook = Parline(cfg)
    init(hook)
    deliver(hook, run_spans([model(tool_calls=AGENTS_HANDOFF)], agent("triage", "None")))
    deliver(hook, run_spans([model(tool_calls=AGENTS_TOOLCALL), release_tool(), model()],
                            agent("scout", "")))
    sentry_sdk.flush()
    issues = [e for e in transport.events() if e.get("logger") == "parline"]
    assert [e["fingerprint"][1] for e in issues] == ["scout"]   # the silent run only


def test_handoff_prefixes_accept_a_single_string(cfg):
    hook = Parline(cfg, handoff_prefixes="route_to_")
    assert hook.config.handoff_prefixes == ("route_to_",)
    a = deliver(hook, run_spans([model(tool_calls='[{"name": "route_to_billing"}]')],
                                agent("router")))[-1]["attributes"]
    assert a["parline.path.signature"] == "=>handoff"
