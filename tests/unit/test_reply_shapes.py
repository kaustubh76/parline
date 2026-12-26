"""How a run ends, read from the reply shapes Sentry's own AI integrations write.

RECORDED values were captured from sentry-sdk 3.1.0 driving openai 3.76.1 (OpenAIIntegration)
and openai-agents 0.30.0 (OpenAIAgentsIntegration) against a fake OpenRouter, offline.
SOURCE values follow the integration's code in sentry-sdk 3.1.0 (google_genai and langchain
serialise lists of strings and of tool-call dicts).
"""

import json

import pytest

from parline.path.classify import read_reply, recorded_empty_output, terminal_outcome

pytestmark = pytest.mark.unit

TEXT = "gen_ai.response.text"
CALLS = "gen_ai.response.tool_calls"
OUT = "gen_ai.output.messages"

# ---- RECORDED: OpenAIIntegration, Chat Completions. The reply message is dumped with missing
# values as the string "None", and a single tool call is unpacked from its one-item list.
_NONES = '"refusal": "None", "role": "assistant", "annotations": "None", "audio": "None", ' \
         '"function_call": "None"'
OPENAI_TOOLCALL = ('{"content": "None", ' + _NONES + ', "tool_calls": {"id": "call_1", '
                   r'"function": {"arguments": "{\"repo\": \"psf/requests\"}", '
                   '"name": "get_latest_release"}, "type": "function"}}')
OPENAI_TWO_CALLS = ('{"content": "None", ' + _NONES + ', "tool_calls": [{"id": "c1", '
                    '"function": {"arguments": "{}", "name": "get_latest_release"}, '
                    '"type": "function"}, {"id": "c2", "function": {"arguments": "{}", '
                    '"name": "search_issues"}, "type": "function"}]}')
OPENAI_HANDOFF = ('{"content": "None", ' + _NONES + ', "tool_calls": {"id": "c3", '
                  '"function": {"arguments": "{}", "name": "transfer_to_scout"}, '
                  '"type": "function"}}')
OPENAI_TEXT_AND_CALL = ('{"content": "Checking.", ' + _NONES + ', "tool_calls": {"id": "c4", '
                        '"function": {"arguments": "{}", "name": "get_latest_release"}, '
                        '"type": "function"}}')
OPENAI_EMPTY = '{"content": "", ' + _NONES + ', "tool_calls": "None"}'
OPENAI_TEXT = '{"content": "The latest release is v2.32.3.", ' + _NONES + ', "tool_calls": "None"}'

# ---- RECORDED: OpenAIAgentsIntegration (chat-completions model). Tool calls and text go to
# separate attributes; an empty final reply leaves both out of the model span.
AGENTS_TOOLCALL = (r'[{"arguments": "{\"repo\": \"psf/requests\"}", "call_id": "call_2", '
                   '"name": "get_latest_release", "type": "function_call", "id": "__fake_id__", '
                   '"async_": null, "caller": null, "namespace": null, "status": null, '
                   '"provider_data": {"model": "qwen/qwen3.8-27b", "response_id": "gen-2"}}]')
AGENTS_HANDOFF = ('[{"arguments": "{}", "call_id": "call_1", "name": "transfer_to_scout", '
                  '"type": "function_call", "id": "__fake_id__", "async_": null, "caller": null, '
                  '"namespace": null, "status": null, "provider_data": '
                  '{"model": "qwen/qwen3.8-27b", "response_id": "gen-1"}}]')

# ---- SOURCE: google_genai (safe_serialize of lists) and langchain (tool-call dicts).
GOOGLE_TEXT = json.dumps(["It is sunny."])
GOOGLE_EMPTY = json.dumps([""])
GOOGLE_CALL = json.dumps([{"name": "get_weather", "args": {"city": "Pune"}}])
LANGCHAIN_HANDBACK = json.dumps([{"name": "transfer_back_to_supervisor", "args": {},
                                  "id": "call_9", "type": "tool_call"}])


@pytest.mark.parametrize("attrs,expected", [
    ({TEXT: OPENAI_TOOLCALL}, "toolcall"),
    ({TEXT: OPENAI_TWO_CALLS}, "toolcall"),
    ({TEXT: OPENAI_HANDOFF}, "handoff"),
    ({TEXT: OPENAI_TEXT_AND_CALL}, "toolcall"),       # a call still pending: not an answer
    ({TEXT: OPENAI_EMPTY}, "silent"),                 # "None" strings are not text
    ({TEXT: OPENAI_TEXT}, "answer"),
    ({CALLS: AGENTS_TOOLCALL}, "toolcall"),
    ({CALLS: AGENTS_HANDOFF}, "handoff"),
    ({TEXT: "v2.32.3"}, "answer"),
    ({TEXT: ""}, "silent"),
    ({TEXT: GOOGLE_TEXT}, "answer"),
    ({TEXT: GOOGLE_EMPTY}, "silent"),
    ({CALLS: GOOGLE_CALL}, "toolcall"),
    ({CALLS: LANGCHAIN_HANDBACK}, "handoff"),
    ({CALLS: GOOGLE_CALL, TEXT: GOOGLE_TEXT}, "toolcall"),
])
def test_terminal_from_integration_shapes(attrs, expected):
    assert terminal_outcome(attrs, "ok") == expected


def test_no_reply_recorded_is_not_silent():
    """Output collection off: nothing to read, so the finish reason (or ``answer``) decides."""
    assert read_reply({}) is None
    assert terminal_outcome({}, "ok") == "answer"
    assert terminal_outcome({"gen_ai.response.finish_reasons": '["tool_calls"]'}, "ok") == "toolcall"


def test_output_messages_win_over_response_text():
    msg = json.dumps([{"role": "assistant", "parts": [{"type": "text", "content": "v1.2"}]}])
    assert terminal_outcome({OUT: msg, TEXT: OPENAI_EMPTY}, "ok") == "answer"
    assert terminal_outcome({OUT: msg, CALLS: AGENTS_TOOLCALL}, "ok") == "answer"


def test_status_and_truncation_still_come_first():
    assert terminal_outcome({TEXT: OPENAI_TEXT}, "internal_error") == "crash"
    assert terminal_outcome({TEXT: OPENAI_HANDOFF,
                             "gen_ai.response.finish_reasons": '["length"]'}, "ok") == "truncated"


def test_handoff_needs_every_call_to_be_a_handoff():
    mixed = json.dumps([{"name": "transfer_to_scout"}, {"name": "get_latest_release"}])
    assert terminal_outcome({CALLS: mixed}, "ok") == "toolcall"
    unnamed = json.dumps([{"type": "function_call"}])
    assert terminal_outcome({CALLS: unnamed}, "ok") == "toolcall"


def test_handoff_prefixes_are_configurable():
    route = json.dumps([{"name": "route_to_billing"}])
    assert terminal_outcome({CALLS: route}, "ok") == "toolcall"
    assert terminal_outcome({CALLS: route}, "ok", ("route_to_",)) == "handoff"
    assert terminal_outcome({CALLS: AGENTS_HANDOFF}, "ok", ()) == "toolcall"
    assert terminal_outcome({CALLS: AGENTS_HANDOFF}, "ok", ("",)) == "toolcall"  # "" is no prefix


def test_read_reply_names_the_requested_tools():
    assert read_reply({TEXT: OPENAI_TWO_CALLS}).calls == ("get_latest_release", "search_issues")
    assert read_reply({CALLS: AGENTS_HANDOFF}).calls == ("transfer_to_scout",)
    assert read_reply({TEXT: OPENAI_TEXT}).text == "The latest release is v2.32.3."
    parts = json.dumps([{"role": "assistant", "parts": [{"type": "tool_call", "name": "x"}]}])
    assert read_reply({OUT: parts}).calls == ("x",)


@pytest.mark.parametrize("attrs,empty", [
    ({TEXT: ""}, True),                    # RECORDED: agent span, run ended without a reply
    ({TEXT: "None"}, True),                # RECORDED: agent span after a handoff or an error
    ({TEXT: "v2.32.3"}, False),            # RECORDED: agent span, final answer
    ({}, False),                           # nothing recorded is not an empty output
    ({CALLS: AGENTS_TOOLCALL}, False),
])
def test_recorded_empty_output(attrs, empty):
    assert recorded_empty_output(attrs) is empty


@pytest.mark.parametrize("junk", [None, 7, 3.5, True, [None, 1, {}], {"tool_calls": [None, "x"]},
                                  "{not json", "[", '{"content": null}', b"\xff\xfe"])
def test_never_raises_on_odd_values(junk):
    for key in (TEXT, CALLS, OUT):
        assert terminal_outcome({key: junk}, "ok") in {"answer", "toolcall", "silent", "handoff"}
