"""Data types shared across modules. Complete (a contract).

Rules:
* Plain dataclasses, no behaviour beyond trivial derived properties.
* Money is USD as float; token counts are int; timestamps are float seconds.
* ``None`` means "unknown", never zero. Zero means zero.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

StepKind = Literal["tool", "chat", "agent"]


@dataclass
class Step:
    """One model call, tool call or sub-agent inside a run."""
    kind: StepKind
    name: str                      # tool name, model name, or sub-agent name
    outcome: str                   # tool: an OUTCOME; chat: a terminal; agent: ok|degraded|error
    start: float
    end: float
    span_id: str = ""
    status: str = "ok"             # span status as Sentry saw it
    args_key: str = ""             # canonical tool arguments (sorted-key JSON, ≤300 chars)
    tokens_in: int = 0
    tokens_out: int = 0
    mark: Mark | None = None  # chat steps only, set during pricing
    reply_seen: bool = True   # chat steps: the span recorded the reply (False: outcome defaulted)

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out


@dataclass(frozen=True)
class Venue:
    """One host selling one model."""
    provider: str
    p_in: float                    # USD per input token
    p_out: float                   # USD per output token
    quantization: str = ""
    uptime: float | None = None


@dataclass(frozen=True)
class Quote:
    """All priced hosts for one model at one point in time."""
    model_id: str
    asof: str                      # ISO-8601 UTC of the price data
    venues: tuple[Venue, ...]


@dataclass(frozen=True)
class Match:
    """Result of resolving a raw model string."""
    model_id: str
    confidence: float              # 0..1
    method: Literal["alias", "exact", "huggingface", "fuzzy"]


@dataclass(frozen=True)
class Mark:
    """Market price of one model call's tokens."""
    model_id: str
    asof: str
    hosts: int
    mid: float                     # median host cost for this token mix
    best: float
    best_host: str
    best_quantization: str
    paid: float | None = None   # billed cost, or the serving host's price
    paid_basis: Literal["billed", "host_price"] | None = None
    host: str | None = None

    @property
    def provider_gap(self) -> float | None:
        return None if self.paid is None else self.paid - self.mid


@dataclass(frozen=True)
class PathResult:
    """What the path module concludes about a run."""
    path_id: str
    signature: str
    verdict: Literal["healthy", "degraded", "broken"]
    motifs: tuple[str, ...]        # most severe first
    terminal: str
    tool_calls: int
    failed_tool_calls: int
    hidden_failures: int           # failed but span status ok
    dead_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class Par:
    cost: float
    lo: float
    hi: float
    calls: float
    duration_s: float
    n: int
    provisional: bool
    pinned: bool = False

    @property
    def per_call(self) -> float:
        return self.cost / self.calls if self.calls else self.cost


@dataclass
class Ledger:
    cost_mid: float = 0.0
    cost_actual: float | None = None
    provider: float = 0.0
    par: float | None = None
    over_par: float | None = None
    ratio: float | None = None
    components: dict[str, float] = field(default_factory=dict)  # every COMPONENT key present
    dominant: str = "none"
    top_span: str = ""
    priced_calls: int = 0
    unpriced_calls: int = 0
    waste_calls: int = 0
    duration_over_s: float | None = None

    @property
    def coverage(self) -> float:
        n = self.priced_calls + self.unpriced_calls
        return self.priced_calls / n if n else 0.0


@dataclass(frozen=True)
class Regression:
    agent: str
    task: str
    release: str
    baseline: str
    change: float
    lo: float
    hi: float
    per_success_before: float
    per_success_after: float
    success_before: float
    success_after: float
    driver: str
    driver_delta: float
    n_before: int
    n_after: int


@dataclass
class RunRecord:
    """One line of out/runs.jsonl (spec 5.6)."""
    ts: float
    duration_s: float
    release: str | None
    environment: str | None
    agent: str
    task: str
    path_id: str
    signature: str
    path_verdict: str
    motifs: list[str]
    tool_calls: int
    failed_tool_calls: int
    sentry_tool_errors: int
    tokens_total: int
    cost_mid: float | None
    cost_actual: float | None
    par: float | None
    par_provisional: bool | None
    over_par: float | None
    ratio: float | None
    dominant: str
    components: dict[str, float]
    coverage: float
    verdict: str
    top_span: str
    host: str | None
    trace_id: str
    span_id: str
    conversation_id: str | None = None
    conversation_spend: float | None = None
    regression: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)
