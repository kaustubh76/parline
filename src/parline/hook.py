"""The Sentry integration point: a ``before_send_span`` callable (spec 4.2).

Usage (the whole public API a user touches):

    sentry_sdk.init(dsn=..., traces_sample_rate=1.0,
                    _experiments={...} if needed, before_send_span=Parline())

Lifecycle per trace (children end before parents, so this works in one pass):
1. tool span arrives   → classify, set parline.outcome / parline.failed, buffer a Step
2. model span arrives  → resolve + mark (OUTSIDE the lock), set parline.cost.*, buffer a Step
3. agent span arrives  → pop the trace buffer, run path analysis, par, ledger,
                         verdict; write agent attributes; append run record;
                         update par book (clean runs only), conversation totals,
                         regression watch; send issues
4. any other span      → returned untouched, O(1)

Non-negotiables (each has a test in tests/integration):
* Never raise. Any exception → log once per type, return the span unchanged.
* Never drop or delay a span; SDK 3.x streams spans, returning None does not drop.
* Re-entrancy: spans created while Parline itself is working (capture_event,
  a stray HTTP span) must pass straight through: thread-local ``busy`` flag.
* Locking: one RLock around buffers and books; never hold it across pricing or
  network or capture_event.
* Memory: buffers are LRU-bounded by max_traces; a trace whose agent span never
  arrives is evicted, not leaked.
* Cost writing obeys config.write_cost: never / billed_only (write Sentry's
  gen_ai.cost.* only when billed) / market (write mid when Sentry has no price).

How "unchanged on failure" is guaranteed: every handler computes its writes into
a fresh dict and the span is touched in exactly one ``dict.update`` at the very
end. An exception anywhere before that leaves the span as it arrived.
Facts the design relies on were measured on sentry-sdk 3.1 (ADR-0001): only
``name`` and ``attributes`` edits survive the callback; ``None`` and non-finite
floats would be stringified, so they are never written.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import math
import threading
import time
from collections import Counter, OrderedDict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

import sentry_sdk

from . import conventions as C
from . import store
from .accounting.ledger import build, classify_run
from .accounting.par import ParBook
from .config import ParlineConfig
from .detect.issues import blind_spend_event, over_par_event, path_event, regression_event
from .detect.regression import RegressionWatch
from .path.classify import (
    classify_tool,
    read_reply,
    recorded_empty_output,
    status_ok,
    terminal_outcome,
)
from .path.motifs import analyse
from .path.signature import ordered
from .pricing.feed import PriceFeed
from .pricing.mark import mark_call
from .pricing.resolve import Resolver
from .types import Ledger, Mark, Match, Par, PathResult, Quote, RunRecord, Step

if TYPE_CHECKING:
    from sentry_sdk._types import Event, SpanJSON

log = logging.getLogger("parline")

_MAX_RUNS_KEPT = 10_000
_MAX_STEPS_PER_TRACE = 1_000
_MAX_ARGS_KEY = 300
_ANCESTOR_HOPS = 64


@dataclass
class _TraceBuffer:
    """Everything seen so far for one trace, until its agent span(s) arrive."""
    parents: dict[str, str | None] = field(default_factory=dict)  # span_id -> parent_span_id
    steps: list[tuple[Step, str | None]] = field(default_factory=list)
    agents: set[str] = field(default_factory=set)                 # agent spans already closed
    dropped: int = 0

    def owner_is(self, parent: str | None, agent_sid: str) -> bool:
        """True if the nearest agent ancestor of a step with this parent is ``agent_sid``."""
        hops = 0
        while parent and hops < _ANCESTOR_HOPS:
            if parent == agent_sid:
                return True
            if parent in self.agents:          # belongs to an inner agent already closed
                return False
            parent = self.parents.get(parent)
            hops += 1
        return False


@dataclass
class _Conversation:
    spend: float = 0.0
    runs: int = 0
    blind: float = 0.0
    over_par: float = 0.0


@dataclass(frozen=True)
class _Priced:
    match: Match | None
    mark: Mark | None
    quote: Quote | None


class Parline:
    def __init__(self, config: ParlineConfig | None = None, **overrides: Any) -> None:
        """``overrides`` are ParlineConfig fields, for one-line setup:
        ``Parline(write_cost="never", evidence={"repo-scout": {"get_latest_release"}})``."""
        cfg = config or ParlineConfig()
        if overrides:
            cfg = dataclasses.replace(cfg, **overrides)
        # a bare string is one tool name, not an iterable of single-letter tool names
        cfg = dataclasses.replace(cfg, evidence={
            str(k): {v} if isinstance(v, str) else set(v) for k, v in cfg.evidence.items()})
        prefixes = cfg.handoff_prefixes
        cfg = dataclasses.replace(cfg, handoff_prefixes=(prefixes,) if isinstance(prefixes, str)
                                  else tuple(str(p) for p in prefixes))
        if cfg.write_cost not in ("never", "billed_only", "market"):
            raise ValueError("write_cost must be never, billed_only or market, "
                             f"not {cfg.write_cost!r}")
        self.config = cfg
        self._feed = PriceFeed(cfg.feed)
        self._resolver = Resolver(self._feed.model_ids(), self._feed.hf_index(), cfg.resolver)
        self._par = ParBook(cfg.par)
        self._regressions = _make_watch(cfg)
        self._lock = threading.RLock()
        self._local = threading.local()
        self._buffers: OrderedDict[str, _TraceBuffer] = OrderedDict()
        self._conversations: OrderedDict[str, _Conversation] = OrderedDict()
        self._runs: deque[RunRecord] = deque(maxlen=_MAX_RUNS_KEPT)
        self._logged: set[str] = set()

    # ================================================================ entry
    def __call__(self, span: SpanJSON, hint: dict[str, Any] | None = None) -> SpanJSON:
        """``before_send_span`` entry point. Returns the (possibly modified) span dict.

        Typed against the SDK's own ``SpanJSON`` so ``before_send_span=Parline()`` type-checks
        in user code; internally the span is handled as the plain dict it is at runtime.
        """
        if getattr(self._local, "busy", False):
            return span                        # a span Parline itself caused: pass through
        self._local.busy = True
        try:
            raw = cast("dict[str, Any]", span)
            writes = self._handle(raw)
            if writes:
                raw["attributes"].update(writes)
        except Exception as exc:               # never break the host's telemetry
            self._log_once(exc)
        finally:
            self._local.busy = False
        return span

    # --------------------------------------------------- extension points
    def on_run(self, record: RunRecord) -> None:
        """Called after each finished run (outside the lock). Default: nothing.
        Subclass to stream records elsewhere."""

    # ------------------------------------------------------------- testing
    # Test seam: ``self._buffers`` is the per-trace LRU (an OrderedDict keyed by trace_id).
    @property
    def runs(self) -> list[RunRecord]:
        """Records seen in this process (bounded to the last 10,000)."""
        with self._lock:
            return list(self._runs)

    def flush(self) -> None:
        """Persist par book, regression state and price cache. Call at exit."""
        for name, fn in (("par book", self._par.flush),
                         ("regression state", getattr(self._regressions, "flush", None)),
                         ("price cache", self._feed.save_cache)):
            if fn is None:
                continue
            try:
                fn()
            except Exception as exc:
                log.warning("parline: could not persist %s (%s)", name, exc)

    # ============================================================ routing
    def _handle(self, span: dict[str, Any]) -> dict[str, Any] | None:
        attrs = span.get("attributes")
        if not isinstance(attrs, dict):
            return None
        op = attrs.get(C.IN_OP)
        if op == C.OP_TOOL:
            return self._on_tool(span, attrs)
        if op in C.OP_CHAT:
            return self._on_chat(span, attrs)
        if op == C.OP_AGENT:
            return self._on_agent(span, attrs)
        self._note_parent(span)               # O(1): keeps ancestry for nested gen_ai spans
        return None

    # ---------------------------------------------------------- buffering
    def _note_parent(self, span: dict[str, Any]) -> None:
        trace_id, sid = span.get("trace_id"), span.get("span_id")
        if not trace_id or not sid:
            return
        with self._lock:
            buf = self._buffers.get(trace_id)
            if buf is not None:               # only traces with gen_ai activity are tracked
                buf.parents[sid] = span.get("parent_span_id")

    def _buffer(self, span: dict[str, Any], step: Step) -> None:
        trace_id, sid = span.get("trace_id"), span.get("span_id")
        if not trace_id or not sid:
            return
        parent = span.get("parent_span_id")
        with self._lock:
            buf = self._buffers.get(trace_id)
            if buf is None:
                buf = self._buffers[trace_id] = _TraceBuffer()
                while len(self._buffers) > self.config.max_traces:
                    self._buffers.popitem(last=False)          # evict the stalest trace
            else:
                self._buffers.move_to_end(trace_id)
            buf.parents[sid] = parent
            if len(buf.steps) < _MAX_STEPS_PER_TRACE:
                buf.steps.append((step, parent))
            else:
                buf.dropped += 1

    def _claim(self, trace_id: str, agent_sid: str, parent: str | None) -> tuple[list[Step], int]:
        """Pop the steps whose nearest agent ancestor is this agent span."""
        with self._lock:
            buf = self._buffers.get(trace_id)
            if buf is None:
                return [], 0
            mine: list[Step] = []
            rest: list[tuple[Step, str | None]] = []
            for step, p in buf.steps:
                if buf.owner_is(p, agent_sid):
                    mine.append(step)
                else:
                    rest.append((step, p))
            buf.steps = rest
            buf.agents.add(agent_sid)
            buf.parents[agent_sid] = parent
            dropped, buf.dropped = buf.dropped, 0
            if parent is None and not rest:   # root agent done, nothing pending: free it now
                del self._buffers[trace_id]
            return mine, dropped

    # ============================================================== tools
    def _on_tool(self, span: dict[str, Any], attrs: Mapping[str, Any]) -> dict[str, Any]:
        status = _status(span)
        outcome = classify_tool(attrs, status, self.config.classifiers)
        start, end = _times(span)
        self._buffer(span, Step(
            kind="tool", name=str(attrs.get(C.IN_TOOL_NAME) or "unknown"), outcome=outcome,
            start=start, end=end, span_id=str(span.get("span_id") or ""),
            status=status or "ok", args_key=_args_key(attrs.get(C.IN_TOOL_ARGS))))
        return {C.T_OUTCOME: outcome, C.T_FAILED: outcome != "ok"}

    # ============================================================= models
    def _on_chat(self, span: dict[str, Any], attrs: Mapping[str, Any]) -> dict[str, Any]:
        status = _status(span)
        raw_model = _str(attrs.get(C.IN_RESPONSE_MODEL)) or _str(attrs.get(C.IN_REQUEST_MODEL))
        tin, tout = _nonneg_int(attrs.get(C.IN_TOKENS_IN)), _nonneg_int(attrs.get(C.IN_TOKENS_OUT))
        provider = _str(attrs.get(C.IN_PROVIDER))
        priced = self._price(raw_model, tin, tout, provider,
                             _str(attrs.get(C.IN_SERVED_BY)), _finite(attrs.get(C.IN_BILLED_USD)))
        start, end = _times(span)
        self._buffer(span, Step(
            kind="chat", name=raw_model or "model",
            outcome=terminal_outcome(attrs, status, self.config.handoff_prefixes),
            start=start, end=end, span_id=str(span.get("span_id") or ""), status=status or "ok",
            tokens_in=tin, tokens_out=tout, mark=priced.mark,
            reply_seen=read_reply(attrs) is not None))
        return self._chat_writes(attrs, raw_model, tin, tout, priced)

    def _price(self, raw_model: str | None, tin: int, tout: int, provider: str | None,
               served_by: str | None, billed: float | None) -> _Priced:
        """Resolve and mark one call. Runs outside the hook lock (may consult the feed)."""
        match = self._resolver.resolve(raw_model)
        if match is None:
            return _Priced(None, None, None)
        quote = self._feed.quote(match.model_id)
        if quote is None or not quote.venues:
            return _Priced(match, None, None)
        mark = mark_call(quote, tin, tout, provider=provider, served_by=served_by,
                         billed_usd=billed)
        return _Priced(match, mark, quote)

    def _chat_writes(self, attrs: Mapping[str, Any], raw_model: str | None, tin: int, tout: int,
                     priced: _Priced) -> dict[str, Any]:
        out: dict[str, Any] = {C.M_PRICED: priced.mark is not None}
        match, mark = priced.match, priced.mark
        if match is not None:
            out[C.M_MODEL_ID] = match.model_id
            out[C.M_MATCH] = f"{match.method}:{match.confidence:g}"
        if mark is None:
            return out
        _put(out, C.M_ASOF, mark.asof)
        _put(out, C.M_HOSTS, mark.hosts)
        _put(out, C.M_COST_MID, mark.mid)
        _put(out, C.M_COST_BEST, mark.best)
        _put(out, C.M_BEST_HOST, mark.best_host)
        _put(out, C.M_BEST_QUANT, mark.best_quantization)
        _put(out, C.M_HOST, mark.host)
        if mark.paid is not None:
            _put(out, C.M_COST_PAID, mark.paid)
            _put(out, C.M_PAID_BASIS, mark.paid_basis)
            _put(out, C.M_PROVIDER_GAP, mark.provider_gap)
        out.update(self._sentry_cost(attrs, raw_model, tin, tout, priced))
        return out

    def _sentry_cost(self, attrs: Mapping[str, Any], raw_model: str | None, tin: int, tout: int,
                     priced: _Priced) -> dict[str, Any]:
        """Sentry's own ``gen_ai.cost.*`` fields, per ``write_cost`` (ADR-0004).

        Never overwrites a cost the app or an integration already set.
        billed_only: only a provider bill. market: also a host price or the market mid,
        and only for model names Sentry cannot price itself (not an exact catalog id).
        """
        mark, quote, match = priced.mark, priced.quote, priced.match
        mode = self.config.write_cost
        if mode == "never" or mark is None or quote is None:
            return {}
        if attrs.get(C.SENTRY_COST_TOTAL) is not None:
            return {}
        if mark.paid_basis == "billed" and mark.paid is not None:
            total, basis = mark.paid, "billed"
        elif mode == "market":
            sentry_prices_it = (match is not None and match.method == "exact"
                                and (raw_model or "").strip().lower() == match.model_id)
            if sentry_prices_it:
                return {}
            if mark.paid_basis == "host_price" and mark.paid is not None:
                total, basis = mark.paid, "host_price"
            else:
                total, basis = mark.mid, "market_mid_equivalent"
        else:
            return {}
        share_in = _input_share(quote, mark, tin, tout)
        out: dict[str, Any] = {}
        _put(out, C.SENTRY_COST_IN, total * share_in)
        _put(out, C.SENTRY_COST_OUT, total * (1.0 - share_in))
        _put(out, C.SENTRY_COST_TOTAL, total)
        _put(out, C.M_COST_BASIS, basis)
        return out

    # ============================================================= agents
    def _on_agent(self, span: dict[str, Any], attrs: Mapping[str, Any]) -> dict[str, Any] | None:
        trace_id, sid = span.get("trace_id"), span.get("span_id")
        if not trace_id or not sid:
            return None                        # cannot be tied to its steps: leave it alone
        trace_id, sid = str(trace_id), str(sid)
        parent = _str(span.get("parent_span_id"))
        steps, dropped = self._claim(trace_id, sid, parent)
        _settle_silent_end(steps, attrs)

        agent = _str(attrs.get(C.IN_AGENT_NAME)) or _str(span.get("name")) or "agent"
        task = _str(attrs.get(self.config.task_attr)) or self.config.default_task
        status = _status(span)
        start, end = _times(span)
        duration = max(0.0, end - start)

        path = analyse(agent, steps, self.config.evidence.get(agent), agent_status=status or "ok")
        broken = path.verdict == "broken"
        par = self._par.get(agent, task)       # judged BEFORE this run can teach par
        ledger = build(steps, par, broken, duration)
        verdict = classify_run(ledger, broken, self.config.on_par_ratio)
        conversation = _str(attrs.get(C.IN_CONVERSATION))
        host = _main_host(steps)

        record = self._record(span, attrs, agent, task, steps, path, par, ledger, verdict,
                              host, conversation, duration, end, dropped)
        writes = self._agent_writes(task, path, par, ledger, verdict, host)

        if _is_clean(path, ledger):
            self._par.record(agent, task, ledger.cost_mid, ledger.priced_calls, duration)
        if conversation:
            writes.update(self._conversation(conversation, ledger, verdict, record))

        events = self._issues(record, path, ledger, par, sid)
        if self._regressions is not None and record.cost_actual is not None:
            regression = self._regressions.observe(record)
            if regression is not None:
                # an infinite rise (nothing succeeded) is not JSON: keep it in the issue only
                record.regression = regression.change if math.isfinite(regression.change) else None
                record.extra["regression_baseline"] = regression.baseline
                events.append(regression_event(regression, trace_id, sid))

        with self._lock:
            self._runs.append(record)
        try:
            store.append_jsonl(self.config.local_log, dataclasses.asdict(record))
        except Exception as exc:
            self._log_once(exc, where="run log")
        for event in events:
            # busy flag is held: any span this creates passes straight through
            sentry_sdk.capture_event(cast("Event", event))
        try:
            self.on_run(record)
        except Exception as exc:
            self._log_once(exc, where="on_run")

        if parent is not None:                 # a sub-agent is one step of its parent's path
            self._buffer(span, Step(kind="agent", name=agent,
                                    outcome={"healthy": "ok", "degraded": "degraded"}.get(
                                        path.verdict, "error"),
                                    start=start, end=end, span_id=sid))
        return writes

    def _record(self, span: Mapping[str, Any], attrs: Mapping[str, Any], agent: str, task: str,
                steps: list[Step], path: PathResult, par: Par | None, ledger: Ledger,
                verdict: str, host: str | None, conversation: str | None, duration: float,
                end: float, dropped: int) -> RunRecord:
        release, environment = _release_env(attrs)
        tools = [s for s in steps if s.kind == "tool"]
        chats = [s for s in steps if s.kind == "chat"]
        marks = [s.mark for s in chats if s.mark is not None]
        models = Counter(m.model_id for m in marks)
        extra: dict[str, Any] = {
            "terminal": path.terminal,
            "tokens_in": sum(s.tokens_in for s in chats),
            "tokens_out": sum(s.tokens_out for s in chats),
            "model_id": models.most_common(1)[0][0] if models else None,
            "prices_asof": marks[0].asof if marks else None,
            "model_calls": ledger.priced_calls + ledger.unpriced_calls,
            "unpriced_calls": ledger.unpriced_calls,
            "waste_calls": ledger.waste_calls,
            "hidden_tool_failures": path.hidden_failures,
        }
        if par is not None:
            extra.update(par_n=par.n, par_lo=par.lo, par_hi=par.hi, par_pinned=par.pinned)
        if dropped:
            extra["steps_dropped"] = dropped
        return RunRecord(
            ts=end or time.time(), duration_s=round(duration, 3), release=release,
            environment=environment, agent=agent, task=task, path_id=path.path_id,
            signature=path.signature, path_verdict=path.verdict, motifs=list(path.motifs),
            tool_calls=path.tool_calls, failed_tool_calls=path.failed_tool_calls,
            sentry_tool_errors=sum(1 for s in tools if not status_ok(s.status)),
            tokens_total=sum(s.tokens for s in steps if s.kind == "chat"),
            cost_mid=ledger.cost_mid if ledger.priced_calls else None,
            cost_actual=ledger.cost_actual,
            par=par.cost if par is not None else None,
            par_provisional=par.provisional if par is not None else None,
            over_par=ledger.over_par, ratio=ledger.ratio, dominant=ledger.dominant,
            components=dict(ledger.components), coverage=round(ledger.coverage, 4),
            verdict=verdict, top_span=ledger.top_span, host=host,
            trace_id=str(span.get("trace_id")), span_id=str(span.get("span_id")),
            conversation_id=conversation, extra=extra,
        )

    def _agent_writes(self, task: str, path: PathResult, par: Par | None, ledger: Ledger,
                      verdict: str, host: str | None) -> dict[str, Any]:
        out: dict[str, Any] = {
            C.A_TASK: task,
            C.A_VERDICT: verdict,
            C.A_PATH_ID: path.path_id,
            C.A_PATH_SIGNATURE: path.signature,
            C.A_PATH_VERDICT: path.verdict,
            C.A_PATH_MOTIFS: ",".join(path.motifs) or "none",
            C.A_TOOL_CALLS: path.tool_calls,
            C.A_FAILED_TOOL_CALLS: path.failed_tool_calls,
            C.A_HIDDEN_FAILURES: path.hidden_failures,
        }
        if ledger.cost_actual is not None:
            _put(out, C.A_COST_MID, ledger.cost_mid)
            _put(out, C.A_COST_ACTUAL, ledger.cost_actual)
        if par is not None:
            _put(out, C.A_PAR, par.cost)
            _put(out, C.A_PAR_LO, par.lo)
            _put(out, C.A_PAR_HI, par.hi)
            _put(out, C.A_PAR_N, par.n)
            out[C.A_PAR_PROVISIONAL] = par.provisional
        if ledger.over_par is not None:
            _put(out, C.A_OVER_PAR, ledger.over_par)
            for name in C.COMPONENTS:
                _put(out, C.component_attr(name), ledger.components.get(name, 0.0))
            out[C.A_DOMINANT] = ledger.dominant
            _put(out, C.A_TOP_SPAN, ledger.top_span or None)
        if ledger.ratio is not None:
            _put(out, C.A_RATIO, ledger.ratio)
            if ledger.cost_actual:
                _put(out, C.A_EFFICIENCY, (ledger.par or 0.0) / ledger.cost_actual)
        _put(out, C.A_DURATION_OVER, ledger.duration_over_s)
        _put(out, C.A_HOST, host)
        return out

    def _conversation(self, conv: str, ledger: Ledger, verdict: str,
                      record: RunRecord) -> dict[str, Any]:
        spend = ledger.cost_actual or 0.0
        with self._lock:
            totals = self._conversations.get(conv)
            if totals is None:
                totals = self._conversations[conv] = _Conversation()
                while len(self._conversations) > self.config.max_conversations:
                    self._conversations.popitem(last=False)
            else:
                self._conversations.move_to_end(conv)
            totals.spend += spend
            totals.runs += 1
            if verdict == "blind":
                totals.blind += spend
            if ledger.over_par is not None and ledger.over_par > 0:
                totals.over_par += ledger.over_par
            snapshot = dataclasses.replace(totals)
        record.conversation_spend = snapshot.spend
        out: dict[str, Any] = {}
        _put(out, C.A_CONV_SPEND, snapshot.spend)
        _put(out, C.A_CONV_RUNS, snapshot.runs)
        _put(out, C.A_CONV_BLIND, snapshot.blind)
        _put(out, C.A_CONV_OVER, snapshot.over_par)
        return out

    def _issues(self, record: RunRecord, path: PathResult, ledger: Ledger, par: Par | None,
                agent_sid: str) -> list[dict[str, Any]]:
        cfg, events = self.config, []
        asof = self._feed.asof
        if path.verdict == "broken":
            if cfg.blind_spend_issues and ledger.priced_calls:
                events.append(blind_spend_event(record, path, ledger,
                                                span_id=ledger.top_span or agent_sid, asof=asof))
        elif (par is not None and not par.provisional and ledger.ratio is not None
              and ledger.ratio >= cfg.over_par_issue_ratio):
            events.append(over_par_event(record, path, ledger, asof=asof))
        if cfg.path_issues and path.verdict != "healthy":
            events.append(path_event(record, path))
        return events

    # ============================================================ logging
    def _log_once(self, exc: BaseException, where: str = "hook") -> None:
        key = f"{where}:{type(exc).__name__}"
        if key in self._logged:
            return
        self._logged.add(key)
        log.warning("parline: %s failed with %s (logged once per type; the span was sent "
                    "unchanged)", where, type(exc).__name__, exc_info=exc)


# ================================================================ helpers
def _make_watch(cfg: ParlineConfig) -> RegressionWatch | None:
    return RegressionWatch(cfg.regression) if cfg.regression.enabled else None


def _is_clean(path: PathResult, ledger: Ledger) -> bool:
    """Only clean runs teach par: healthy path, an answer (or, for a router agent, a
    handoff), every model call priced."""
    return (path.verdict == "healthy" and path.terminal in ("answer", "handoff")
            and ledger.priced_calls > 0 and ledger.unpriced_calls == 0)


def _settle_silent_end(steps: list[Step], agent_attrs: Mapping[str, Any]) -> None:
    """A model span that recorded no reply defaults to ``answer``. If it is the run's last and
    the agent span recorded an empty final output (the OpenAI Agents SDK integration writes
    one), the run ended without a word: ``silent``. Changes nothing when the last model span
    recorded its reply, so instrumentation that writes replies is never second-guessed."""
    chats = [s for s in ordered(steps) if s.kind == "chat"]
    if not chats:
        return
    last = chats[-1]
    if not last.reply_seen and last.outcome == "answer" and recorded_empty_output(agent_attrs):
        last.outcome = "silent"


def _main_host(steps: Iterable[Step]) -> str | None:
    hosts = Counter(s.mark.host for s in steps if s.kind == "chat" and s.mark and s.mark.host)
    return hosts.most_common(1)[0][0] if hosts else None


def _input_share(quote: Quote, mark: Mark, tin: int, tout: int) -> float:
    """Fraction of a call's cost due to input tokens, at the serving host if known, else
    at median per-token prices. Used only to split a total into Sentry's in/out fields."""
    venues = [v for v in quote.venues if mark.host and v.provider == mark.host]
    venues = venues or list(quote.venues)
    p_in = sorted(v.p_in for v in venues)[len(venues) // 2]
    p_out = sorted(v.p_out for v in venues)[len(venues) // 2]
    total = tin * p_in + tout * p_out
    return (tin * p_in) / total if total > 0 else (tin / (tin + tout) if tin + tout else 0.5)


def _release_env(attrs: Mapping[str, Any]) -> tuple[str | None, str | None]:
    release, environment = _str(attrs.get(C.IN_RELEASE)), _str(attrs.get(C.IN_ENVIRONMENT))
    if release is None or environment is None:
        client = sentry_sdk.get_client()
        options = client.options if client.is_active() else {}
        release = release or _str(options.get("release"))
        environment = environment or _str(options.get("environment"))
    return release, environment


def _args_key(raw: Any) -> str:
    """Canonical tool arguments: sorted-key compact JSON, at most 300 chars."""
    if raw is None:
        return ""
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
        text = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        text = str(raw)
    return text[:_MAX_ARGS_KEY]


def _status(span: Mapping[str, Any]) -> str | None:
    s = span.get("status")
    return s if isinstance(s, str) else None


def _times(span: Mapping[str, Any]) -> tuple[float, float]:
    start = _finite(span.get("start_timestamp")) or 0.0
    end = _finite(span.get("end_timestamp"))
    return start, end if end is not None else start


def _str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _nonneg_int(value: Any) -> int:
    x = _finite(value)
    return int(x) if x is not None and x > 0 else 0


def _put(out: dict[str, Any], key: str, value: Any) -> None:
    """Write only values Sentry keeps as typed attributes: never None, never NaN/inf."""
    if value is None:
        return
    if isinstance(value, float) and not math.isfinite(value):
        return
    out[key] = value
