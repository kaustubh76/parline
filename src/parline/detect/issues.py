"""Issue events Parline raises (spec 5.5). Three kinds, each with a stable fingerprint.

| Issue            | Level   | Fingerprint                                     |
|------------------|---------|-------------------------------------------------|
| Blind spend      | error   | ["parline", agent, task, "failure"]             |
| Over par         | warning | ["parline", agent, task, dominant]              |
| Spend Regression | warning | ["parline-regression", agent, task, release]    |

Every event:
* ``logger: parline``
* ``contexts.trace`` = {trace_id, span_id}: span_id is the span the issue should
  open on (blind: most expensive model span; over par: top_span; regression: the
  agent span that triggered the check). This is what makes the issue land inside
  the trace view.
* contexts ``parline`` + ``parline_shortfall``, or ``spend_regression``
* tags: parline.task, parline.verdict | parline.kind, parline.dominant | parline.driver,
  gen_ai.agent.name, conversation_id when present
Must be sent with the hook's re-entrancy guard held (capture_event may create spans).

Titles are product copy; tests assert them exactly. Money renders as ``$0.0021``
(4 significant decimals below $1), ratios as ``2.4x``, changes as ``+37%``.

Context values are display strings (money with its unit, intervals with both
ends): Sentry renders contexts as a key/value table for a human reading the
issue. Machine-readable numbers live on the agent span and in the run log.
"""

from __future__ import annotations

import math
from typing import Any

from .. import conventions as C
from ..types import Ledger, PathResult, Regression, RunRecord

CAUSE_PHRASES = {
    "failure": "the run failed",
    "waste": "mostly retries that bought nothing",
    "detour": "mostly extra turns beyond par",
    "bloat": "mostly bigger prompts on the same path",
    "provider": "mostly a pricier host than the market",
}
_MINUS = "\u2212"
TAG_AGENT = C.IN_AGENT_NAME
TAG_CONVERSATION = "conversation_id"


def money(usd: float) -> str:
    """``$0.0021``; ``$1.23`` at or above one dollar; ``−$0.0004`` for negatives.

    Below a tenth of a cent, four decimals would read ``$0.0000``; two significant
    digits are shown instead (``$0.00042``, ``$0.000042``) so cheap calls stay visible.
    """
    if not math.isfinite(usd):
        return "n/a"
    sign = _MINUS if usd < 0 else ""
    x = abs(usd)
    if x >= 1:
        body = f"{x:,.2f}"
    elif x >= 0.001 or x == 0:
        body = f"{x:.4f}"
    else:
        decimals = -math.floor(math.log10(x)) + 1
        body = f"{x:.{decimals}f}".rstrip("0")
    return f"{sign}${body}"


def ratio_text(r: float) -> str:
    return f"{r:.1f}x"


def pct(change: float) -> str:
    """``+37%``; ``+∞%`` when the after-value is infinite (no successes at all)."""
    if math.isinf(change):
        return "+\u221e%" if change > 0 else "\u2212\u221e%"
    text = f"{change * 100:+.0f}%"
    return text.replace("-", _MINUS, 1) if text.startswith("-") else text


def _base_tags(rec: RunRecord) -> dict[str, str]:
    tags = {C.TAG_TASK: rec.task, TAG_AGENT: rec.agent}
    if rec.conversation_id:
        tags[TAG_CONVERSATION] = str(rec.conversation_id)
    return tags


def _shortfall(ledger: Ledger) -> dict[str, str]:
    return {c: money(ledger.components.get(c, 0.0)) for c in C.COMPONENTS}


def _run_context(rec: RunRecord, path: PathResult, ledger: Ledger,
                 asof: str | None) -> dict[str, Any]:
    ctx: dict[str, Any] = {
        "actual": money(ledger.cost_actual if ledger.cost_actual is not None else ledger.cost_mid),
        "market_mid": money(ledger.cost_mid),
        "verdict": rec.verdict,
        "path": path.signature,
        "path_id": path.path_id,
        "path_verdict": path.verdict,
        "motifs": ", ".join(path.motifs) or "none",
        "tool_calls": f"{path.tool_calls} ({path.failed_tool_calls} failed, "
                      f"{path.hidden_failures} hidden from Sentry)",
        "model_calls": f"{ledger.priced_calls} priced, {ledger.unpriced_calls} unpriced",
        "dominant": ledger.dominant,
        "top_span": ledger.top_span or "n/a",
    }
    if rec.par is not None:
        ctx["par"] = money(rec.par)
        ctx["par_runs"] = rec.extra.get("par_n", "n/a")
        lo, hi = rec.extra.get("par_lo"), rec.extra.get("par_hi")
        if isinstance(lo, float) and isinstance(hi, float):
            ctx["par_interval_90"] = f"{money(lo)} .. {money(hi)}"
        ctx["par_provisional"] = bool(rec.par_provisional)
    if ledger.over_par is not None:
        ctx["over_par"] = money(ledger.over_par)
    if ledger.ratio is not None:
        ctx["ratio"] = ratio_text(ledger.ratio)
    if rec.host:
        ctx["host"] = rec.host
    if asof:
        ctx["prices_asof"] = asof
    return ctx


def blind_spend_event(rec: RunRecord, path: PathResult, ledger: Ledger,
                      span_id: str, asof: str | None = None) -> dict[str, Any]:
    """Title: ``[{agent}/{task}] blind spend: the run failed and {money(actual)} bought nothing``.
    Culprit: first broken motif. Fingerprint/level per table."""
    actual = ledger.cost_actual if ledger.cost_actual is not None else ledger.cost_mid
    title = (f"[{rec.agent}/{rec.task}] blind spend: the run failed and {money(actual)} "
             "bought nothing")
    broken = [m for m in path.motifs if m in C.BROKEN_MOTIFS]
    tags = _base_tags(rec)
    tags.update({C.TAG_VERDICT: "blind", C.TAG_DOMINANT: "failure"})
    return {
        "level": "error",
        "logger": C.ISSUE_LOGGER,
        "message": title,
        "culprit": broken[0] if broken else "failure",
        "fingerprint": ["parline", rec.agent, rec.task, "failure"],
        "tags": tags,
        "contexts": {
            "trace": {"trace_id": rec.trace_id, "span_id": span_id},
            C.CTX_PARLINE: _run_context(rec, path, ledger, asof),
            C.CTX_SHORTFALL: _shortfall(ledger),
        },
    }


def over_par_event(rec: RunRecord, path: PathResult, ledger: Ledger,
                   asof: str | None = None) -> dict[str, Any]:
    """Title:
    ``[{agent}/{task}] {ratio:.1f}x par: {money(over)} over par, {CAUSE_PHRASES[dominant]}``.
    Only for non-provisional par and ratio ≥ over_par_issue_ratio (caller checks)."""
    dominant = ledger.dominant if ledger.dominant in CAUSE_PHRASES else "bloat"
    ratio = ledger.ratio or 0.0
    over = ledger.over_par or 0.0
    title = (f"[{rec.agent}/{rec.task}] {ratio_text(ratio)} par: {money(over)} over par, "
             f"{CAUSE_PHRASES[dominant]}")
    tags = _base_tags(rec)
    tags.update({C.TAG_VERDICT: rec.verdict, C.TAG_DOMINANT: dominant})
    return {
        "level": "warning",
        "logger": C.ISSUE_LOGGER,
        "message": title,
        "culprit": dominant,
        "fingerprint": ["parline", rec.agent, rec.task, dominant],
        "tags": tags,
        "contexts": {
            "trace": {"trace_id": rec.trace_id, "span_id": ledger.top_span or rec.span_id},
            C.CTX_PARLINE: _run_context(rec, path, ledger, asof),
            C.CTX_SHORTFALL: _shortfall(ledger),
        },
    }


def regression_event(reg: Regression, trace_id: str, span_id: str) -> dict[str, Any]:
    """Title: ``Spend Regression [{agent}/{task}]: spend per successful run {+x%} in {release}``.
    Message adds: 90% interval, baseline release, success before → after, driver and its delta.

    The title must stay exactly the message (Sentry derives the issue title from it), so
    the details listed above live in the ``spend_regression`` context.
    """
    title = (f"Spend Regression [{reg.agent}/{reg.task}]: spend per successful run "
             f"{pct(reg.change)} in {reg.release}")
    return {
        "level": "warning",
        "logger": C.ISSUE_LOGGER,
        "message": title,
        "culprit": reg.driver,
        "fingerprint": ["parline-regression", reg.agent, reg.task, reg.release],
        "tags": {C.TAG_TASK: reg.task, C.TAG_KIND: C.KIND_SPEND_REGRESSION,
                 C.TAG_DRIVER: reg.driver, C.TAG_BASELINE: reg.baseline, TAG_AGENT: reg.agent},
        "contexts": {
            "trace": {"trace_id": trace_id, "span_id": span_id},
            C.CTX_REGRESSION: {
                "release": reg.release,
                "baseline": reg.baseline,
                "change": pct(reg.change),
                "interval_90": f"{pct(reg.lo)} .. {pct(reg.hi)}",
                "spend_per_success": f"{money(reg.per_success_before)} -> "
                                     f"{money(reg.per_success_after)}",
                "success_rate": f"{reg.success_before:.0%} -> {reg.success_after:.0%}",
                "driver": reg.driver,
                "driver_delta_per_run": money(reg.driver_delta),
                "runs": f"{reg.n_before} -> {reg.n_after}",
            },
        },
    }


def path_event(rec: RunRecord, path: PathResult) -> dict[str, Any]:
    """Optional behaviour issue (``path_issues=True``): one issue per distinct bad path."""
    head = path.motifs[0] if path.motifs else path.verdict
    title = f"[{rec.agent}/{rec.task}] path {path.verdict}: {head} ({path.signature})"
    return {
        "level": "error" if path.verdict == "broken" else "warning",
        "logger": C.ISSUE_LOGGER,
        "message": title,
        "culprit": head,
        "fingerprint": ["parline-path", rec.agent, path.path_id],
        "tags": {**_base_tags(rec), C.TAG_VERDICT: rec.verdict},
        "contexts": {"trace": {"trace_id": rec.trace_id, "span_id": rec.span_id},
                     C.CTX_PARLINE: {"path": path.signature, "motifs": ", ".join(path.motifs)}},
    }


def fingerprint(event: dict[str, Any]) -> list[str]:
    return list(event.get("fingerprint", []))


def title(event: dict[str, Any]) -> str | None:
    """The title Sentry will show: message.formatted / message."""
    msg = event.get("message")
    if isinstance(msg, dict):
        return msg.get("formatted") or msg.get("message")
    return msg if isinstance(msg, str) else None
