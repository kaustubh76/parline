"""Every name Parline reads or writes. The single place to change one.

This module is a *contract*, not an implementation: it is complete. Spec
section 5 lists the same names; ``tests/unit/test_conventions.py`` keeps the
two in step. Never write an attribute name as a string literal anywhere else.
"""

from __future__ import annotations

from typing import Final

# --------------------------------------------------------------- span ops
OP_AGENT: Final = "gen_ai.invoke_agent"
OP_TOOL: Final = "gen_ai.execute_tool"
OP_CHAT: Final = frozenset({"gen_ai.chat", "gen_ai.generate_content", "gen_ai.text_completion"})

# ------------------------------------------------------ input attributes
IN_OP: Final = "sentry.op"
IN_AGENT_NAME: Final = "gen_ai.agent.name"
IN_CONVERSATION: Final = "gen_ai.conversation.id"
IN_RELEASE: Final = "sentry.release"             # applied to every span by SDK 3.x (ADR-0001)
IN_ENVIRONMENT: Final = "sentry.environment"
IN_REQUEST_MODEL: Final = "gen_ai.request.model"
IN_RESPONSE_MODEL: Final = "gen_ai.response.model"
IN_PROVIDER: Final = "gen_ai.provider.name"
IN_TOKENS_IN: Final = "gen_ai.usage.input_tokens"
IN_TOKENS_OUT: Final = "gen_ai.usage.output_tokens"
IN_OUTPUT_MESSAGES: Final = "gen_ai.output.messages"
# Sentry's OpenAI, OpenAI Agents, LangChain, LiteLLM and Google GenAI integrations write the
# reply here instead of gen_ai.output.messages (sentry-sdk 3.1)
IN_RESPONSE_TEXT: Final = "gen_ai.response.text"
IN_RESPONSE_TOOL_CALLS: Final = "gen_ai.response.tool_calls"
IN_FINISH_REASONS: Final = "gen_ai.response.finish_reasons"
IN_TOOL_NAME: Final = "gen_ai.tool.name"
IN_TOOL_ARGS: Final = "gen_ai.tool.call.arguments"
IN_TOOL_RESULT: Final = "gen_ai.tool.call.result"
IN_HTTP_STATUS: Final = "http.response.status_code"
IN_ERROR_TYPE: Final = "error.type"
IN_STATUS_MESSAGE: Final = "sentry.status.message"
IN_BILLED_USD: Final = "parline.billed_usd"      # set by the app when the provider bills per call
IN_SERVED_BY: Final = "parline.served_by"        # set by the app when the provider names the host

# ---------------------------------------------------- Sentry cost fields
SENTRY_COST_IN: Final = "gen_ai.cost.input_tokens"
SENTRY_COST_OUT: Final = "gen_ai.cost.output_tokens"
SENTRY_COST_TOTAL: Final = "gen_ai.cost.total_tokens"

# ------------------------------------------------------ model span output
M_PRICED: Final = "parline.priced"
M_MODEL_ID: Final = "parline.model_id"
M_MATCH: Final = "parline.match"
M_ASOF: Final = "parline.mark.asof"
M_HOSTS: Final = "parline.hosts"
M_COST_MID: Final = "parline.cost.mid"
M_COST_BEST: Final = "parline.cost.best"
M_BEST_HOST: Final = "parline.best_host"
M_BEST_QUANT: Final = "parline.best_host.quantization"
M_COST_PAID: Final = "parline.cost.paid"
M_PAID_BASIS: Final = "parline.cost.paid_basis"
M_HOST: Final = "parline.host"
M_PROVIDER_GAP: Final = "parline.provider_gap"
M_COST_BASIS: Final = "parline.cost.basis"

# ------------------------------------------------------- tool span output
T_OUTCOME: Final = "parline.outcome"
T_FAILED: Final = "parline.failed"

# ------------------------------------------------------ agent span output
A_TASK: Final = "parline.task"
A_VERDICT: Final = "parline.verdict"
A_PATH_ID: Final = "parline.path.id"
A_PATH_SIGNATURE: Final = "parline.path.signature"
A_PATH_VERDICT: Final = "parline.path.verdict"
A_PATH_MOTIFS: Final = "parline.path.motifs"
A_TOOL_CALLS: Final = "parline.tool_calls"
A_FAILED_TOOL_CALLS: Final = "parline.failed_tool_calls"
A_HIDDEN_FAILURES: Final = "parline.hidden_tool_failures"
A_COST_MID: Final = "parline.cost.mid"
A_COST_ACTUAL: Final = "parline.cost.actual"
A_PAR: Final = "parline.par"
A_PAR_LO: Final = "parline.par.lo"
A_PAR_HI: Final = "parline.par.hi"
A_PAR_N: Final = "parline.par.n"
A_PAR_PROVISIONAL: Final = "parline.par.provisional"
A_OVER_PAR: Final = "parline.over_par.usd"
A_COMPONENT_PREFIX: Final = "parline.c."          # + one of COMPONENTS
A_RATIO: Final = "parline.ratio"
A_EFFICIENCY: Final = "parline.efficiency"
A_DOMINANT: Final = "parline.dominant"
A_TOP_SPAN: Final = "parline.top_span"
A_DURATION_OVER: Final = "parline.duration_over_par_s"
A_HOST: Final = "parline.host"
A_CONV_SPEND: Final = "parline.conversation.spend"
A_CONV_RUNS: Final = "parline.conversation.runs"
A_CONV_BLIND: Final = "parline.conversation.blind_spend"
A_CONV_OVER: Final = "parline.conversation.over_par"

# ------------------------------------------------------------ vocabularies
OUTCOMES: Final = ("ok", "empty", "notfound", "ratelimit", "denied", "invalid", "timeout", "error")
FAILED_OUTCOMES: Final = frozenset(OUTCOMES) - {"ok"}
TERMINALS: Final = ("answer", "budget", "truncated", "silent", "crash", "nomodel", "handoff")
# default names of handoff tools: OpenAI Agents SDK (transfer_to_<agent>) and LangGraph
# supervisors (transfer_to_<agent>, transfer_back_to_<supervisor>)
HANDOFF_PREFIXES: Final = ("transfer_to_", "transfer_back_to_")
PATH_VERDICTS: Final = ("healthy", "degraded", "broken")
BROKEN_MOTIFS: Final = ("crash", "silent_end", "budget_exhausted", "answered_without_data",
                        "ungrounded_answer")
DEGRADED_MOTIFS: Final = ("retry_loop", "arg_guessing", "same_args_retry", "oscillation",
                          "dead_tool")
COMPONENTS: Final = ("failure", "waste", "detour", "bloat", "provider")  # order = tie-break order
RUN_VERDICTS: Final = ("on_par", "over_par", "far_over_par", "blind", "no_par_yet", "unpriced")
COST_BASES: Final = ("billed", "host_price", "market_mid_equivalent")
LOCAL_PROVIDERS: Final = frozenset({"ollama", "llama.cpp", "llamacpp", "lmstudio", "vllm-local",
                                    "local", "mlx", "scripted"})

# ------------------------------------------------------------------ issues
ISSUE_LOGGER: Final = "parline"
TAG_TASK: Final = "parline.task"
TAG_VERDICT: Final = "parline.verdict"
TAG_DOMINANT: Final = "parline.dominant"
TAG_KIND: Final = "parline.kind"
TAG_DRIVER: Final = "parline.driver"
TAG_BASELINE: Final = "parline.baseline"
KIND_SPEND_REGRESSION: Final = "spend_regression"
CTX_PARLINE: Final = "parline"
CTX_SHORTFALL: Final = "parline_shortfall"
CTX_REGRESSION: Final = "spend_regression"


def component_attr(name: str) -> str:
    """``parline.c.waste`` etc. Raises if ``name`` is not a component."""
    if name not in COMPONENTS:
        raise ValueError(f"unknown component {name!r}")
    return A_COMPONENT_PREFIX + name
