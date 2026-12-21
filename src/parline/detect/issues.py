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
"""

from __future__ import annotations

from ..types import Ledger, PathResult, Regression, RunRecord

CAUSE_PHRASES = {
    "failure": "the run failed",
    "waste": "mostly retries that bought nothing",
    "detour": "mostly extra turns beyond par",
    "bloat": "mostly bigger prompts on the same path",
    "provider": "mostly a pricier host than the market",
}


def money(usd: float) -> str:
    """``$0.0021``; ``$1.23`` at or above one dollar; ``−$0.0004`` for negatives."""
    raise NotImplementedError


def blind_spend_event(rec: RunRecord, path: PathResult, ledger: Ledger,
                      span_id: str) -> dict:
    """Title: ``[{agent}/{task}] blind spend: the run failed and {money(actual)} bought nothing``.
    Culprit: first broken motif. Fingerprint/level per table."""
    raise NotImplementedError("issues.blind_spend_event")


def over_par_event(rec: RunRecord, path: PathResult, ledger: Ledger) -> dict:
    """Title:
    ``[{agent}/{task}] {ratio:.1f}x par: {money(over)} over par, {CAUSE_PHRASES[dominant]}``.
    Only for non-provisional par and ratio ≥ over_par_issue_ratio (caller checks)."""
    raise NotImplementedError("issues.over_par_event")


def regression_event(reg: Regression, trace_id: str, span_id: str) -> dict:
    """Title: ``Spend Regression [{agent}/{task}]: spend per successful run {+x%} in {release}``.
    Message adds: 90% interval, baseline release, success before → after, driver and its delta."""
    raise NotImplementedError("issues.regression_event")


def fingerprint(event: dict) -> list[str]:
    return list(event.get("fingerprint", []))


def title(event: dict) -> str | None:
    """The title Sentry will show: message.formatted / message."""
    msg = event.get("message")
    if isinstance(msg, dict):
        return msg.get("formatted") or msg.get("message")
    return msg
