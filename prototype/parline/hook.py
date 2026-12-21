"""Parline: par and shortfall accounting for agent runs, inside Sentry.

    sentry_sdk.init(..., before_send_span=Parline())

On every model span (before it is sent):
    * resolve the model to a market id, mark the tokens at the live market
      mid and best host (``parline.cost.mid``, ``parline.cost.best``), and at
      the host you actually used when it is known (``parline.cost.paid``);
    * for models Sentry cannot price (local, self-hosted, renamed), write the
      mark into ``gen_ai.cost.*`` so Sentry's own cost widgets stop reading $0.
      The basis is labelled on the span: ``parline.cost.basis``.

On every agent span (before it is sent), using Pathprint's path analysis:
    * look up par for (agent, task): the median cost of clean runs, with a
      bootstrap confidence interval;
    * split the run's cost above par into failure / waste / detour / bloat /
      provider, name the dominant cause and the span that carries most of it;
    * raise a Sentry issue for blind spend (a failed run) and for runs far
      over par, fingerprinted by (agent, task, cause), linked to that span;
    * feed clean runs back into par.
"""

from __future__ import annotations

from collections import Counter, OrderedDict
from typing import Any, Dict, List, Optional

import sentry_sdk

from pathprint import Pathprint
from pathprint.motifs import Analysis
from pathprint.signature import Step

from .feed import PriceFeed
from .ledger import COMPONENTS, Ledger, build
from .par import ParBook
from .regression import Regression, RegressionWatch
from .resolve import Resolver

LOCAL_PROVIDERS = {"ollama", "llama.cpp", "llamacpp", "lmstudio", "vllm-local", "local",
                   "scripted", "mlx", "openai-compatible"}

HEADLINE = {
    "failure": "blind spend: the run failed, every call was wasted",
    "waste": "mostly retry waste",
    "detour": "mostly extra steps",
    "bloat": "mostly oversized turns",
    "provider": "mostly overpaying the host",
}


def _money(x: Optional[float]) -> str:
    if x is None:
        return "n/a"
    return f"${x:,.6f}" if abs(x) < 0.01 else f"${x:,.4f}"


class Parline(Pathprint):
    def __init__(
        self,
        feed: Optional[PriceFeed] = None,
        parbook: Optional[ParBook] = None,
        aliases: Optional[Dict[str, str]] = None,
        task_attr: str = "parline.task",
        write_cost: str = "unpriced",       # "unpriced" | "always" | "never"
        over_par_issue_ratio: float = 2.0,
        blind_spend_issues: bool = True,
        path_issues: bool = False,          # Pathprint's own behaviour issues
        regressions: Optional[RegressionWatch] = None,
        **pathprint_kwargs: Any,
    ) -> None:
        pathprint_kwargs.setdefault("capture_issues", path_issues)
        super().__init__(**pathprint_kwargs)
        self.feed = feed or PriceFeed()
        self.resolver = Resolver(self.feed.catalog, aliases)
        self.parbook = parbook or ParBook()
        self.task_attr = task_attr
        self.write_cost = write_cost
        self.over_par_issue_ratio = over_par_issue_ratio
        self.blind_spend_issues = blind_spend_issues
        self.regressions = regressions if regressions is not None else RegressionWatch()
        self._conversations: "OrderedDict[str, Dict[str, float]]" = OrderedDict()

    # ------------------------------------------------------- model spans
    def _on_chat(self, span: Dict[str, Any], attrs: Dict[str, Any], step: Step) -> None:
        raw = attrs.get("gen_ai.response.model") or attrs.get("gen_ai.request.model")
        match = self.resolver.resolve(str(raw) if raw else None)
        if not match:
            attrs["parline.priced"] = False
            return
        quote = self.feed.quote(match.model_id)
        if not quote:
            attrs["parline.priced"] = False
            return
        tin, tout = step.tokens_in, step.tokens_out
        mid = quote.mid_cost(tin, tout)
        best = quote.best(tin, tout)
        provider = str(attrs.get("gen_ai.provider.name") or "").lower()
        venue = None if provider in LOCAL_PROVIDERS else quote.venue(provider)
        paid = venue.cost(tin, tout) if venue else None

        attrs.update({
            "parline.priced": True,
            "parline.model_id": match.model_id,
            "parline.match": f"{match.method}:{match.confidence}",
            "parline.mark.asof": quote.asof,
            "parline.hosts": len(quote.priced),
            "parline.cost.mid": mid,
            "parline.cost.best": best.cost(tin, tout) if best else None,
            "parline.best_host": best.provider if best else None,
            "parline.best_host.quantization": (best.quantization or "unknown") if best else None,
        })
        if paid is not None:
            attrs["parline.cost.paid"] = paid
            attrs["parline.host"] = venue.provider
            attrs["parline.provider_gap"] = paid - mid

        sentry_unpriceable = match.method != "exact"
        if self.write_cost == "always" or (self.write_cost == "unpriced" and sentry_unpriceable
                                           and attrs.get("gen_ai.cost.total_tokens") is None):
            price = venue or None
            if price is not None:
                cin, cout = tin * price.p_in, tout * price.p_out
                basis = f"host:{price.provider}"
            else:  # market-equivalent at the mid, split by the mid's own mix
                tot = (best.cost(tin, tout) if best else 0.0) or 1.0
                share_in = (tin * best.p_in / tot) if best else 0.5
                cin, cout = mid * share_in, mid * (1 - share_in)
                basis = "market_mid_equivalent"
            attrs["gen_ai.cost.input_tokens"] = cin
            attrs["gen_ai.cost.output_tokens"] = cout
            attrs["gen_ai.cost.total_tokens"] = cin + cout
            attrs["parline.cost.basis"] = basis
        step.attrs["mid"] = mid
        step.attrs["paid"] = paid
        step.attrs["host"] = venue.provider if venue else (provider or "unknown")

    # ------------------------------------------------------- agent spans
    def _on_run(self, span: Dict[str, Any], attrs: Dict[str, Any], agent: str,
                steps: List[Step], analysis: Analysis, record: Dict[str, Any]) -> None:
        task = str(attrs.get(self.task_attr) or "default")
        start = float(span.get("start_timestamp") or 0)
        end = float(span.get("end_timestamp") or start)
        par = self.parbook.par(agent, task)
        failed = analysis.verdict == "broken"
        L = build(steps, par, failed, duration_s=end - start)

        verdict = self._verdict(L, par, failed)
        out: Dict[str, Any] = {
            "parline.task": task,
            "parline.verdict": verdict,
            "parline.coverage": round(L.coverage, 3),
            "parline.model_calls.unpriced": L.unpriced_calls,
        }
        if L.priced_calls:
            out["parline.cost.mid"] = L.cost_mid
            out["parline.cost.actual"] = L.cost_paid
        if par:
            out.update({"parline.par": par.cost, "parline.par.lo": par.lo, "parline.par.hi": par.hi,
                        "parline.par.n": par.n, "parline.par.provisional": par.provisional,
                        "parline.par.calls": par.calls})
        if L.over_par is not None:
            out["parline.over_par.usd"] = L.over_par
            for c in COMPONENTS:
                out[f"parline.c.{c}"] = L.components[c]
            out["parline.dominant"] = L.dominant or "none"
            if L.ratio is not None:
                out["parline.ratio"] = round(L.ratio, 3)
                out["parline.efficiency"] = round(1 / L.ratio, 3) if L.ratio else None
            if L.top_span:
                out["parline.top_span"] = L.top_span
        if L.duration_over_s is not None:
            out["parline.duration_over_par_s"] = round(L.duration_over_s, 3)
        attrs.update({k: v for k, v in out.items() if v is not None})

        record.update({
            "task": task, "parline_verdict": verdict, "cost_mid": L.cost_mid if L.priced_calls else None,
            "cost_actual": L.cost_paid, "par": par.cost if par else None,
            "par_provisional": par.provisional if par else None,
            "over_par": L.over_par, "ratio": L.ratio, "dominant": L.dominant,
            "components": dict(L.components), "coverage": L.coverage,
            "top_span": L.top_span,
        })

        hosts = Counter(c.attrs.get("host") for c in steps if c.kind == "chat" and c.attrs.get("host"))
        if hosts:
            record["host"] = hosts.most_common(1)[0][0]
            attrs["parline.host"] = record["host"]

        conv = attrs.get("gen_ai.conversation.id")
        if conv and L.priced_calls:
            ct = self._conversation_total(str(conv), L, verdict)
            attrs.update({"parline.conversation.spend": ct["spend"],
                          "parline.conversation.runs": int(ct["runs"]),
                          "parline.conversation.blind_spend": ct["blind"],
                          "parline.conversation.over_par": ct["over_par"]})
            record["conversation_spend"] = ct["spend"]

        if L.priced_calls and self.regressions:
            reg = self.regressions.observe(agent, task, record.get("release"), L.cost_paid,
                                           verdict != "blind", L.components)
            if reg:
                record["regression"] = reg.change
                self._regression_issue(span, reg)

        # learn: clean, fully priced runs move par
        if analysis.verdict == "healthy" and L.priced_calls and not L.unpriced_calls:
            self.parbook.add_clean(agent, task, L.cost_mid, L.priced_calls, end - start)

        if (failed and self.blind_spend_issues and L.priced_calls) or (
                par and not par.provisional and L.ratio is not None
                and L.ratio >= self.over_par_issue_ratio):
            self._issue(span, agent, task, L, par, analysis, record, verdict)

    @staticmethod
    def _verdict(L: Ledger, par, failed: bool) -> str:
        if not L.priced_calls:
            return "unpriced"
        if failed:
            return "blind"
        if par is None or L.ratio is None:
            return "no_par_yet"
        if L.ratio <= 1.25:
            return "on_par"
        return "over_par" if L.ratio < 2.0 else "far_over_par"

    def _issue(self, span: Dict[str, Any], agent: str, task: str, L: Ledger, par,
               analysis: Analysis, record: Dict[str, Any], verdict: str) -> None:
        dom = L.dominant or "failure"
        ratio = f"{L.ratio:.1f}x par" if L.ratio else "no par"
        if verdict == "blind":
            title = (f"[{agent}/{task}] blind spend: the run failed and "
                     f"{_money(L.cost_paid)} bought nothing")
        else:
            title = f"[{agent}/{task}] {ratio}: {_money(L.over_par)} over par, {HEADLINE.get(dom, dom)}"
        lines = {c: _money(L.components[c]) for c in COMPONENTS}
        event = {
            "level": "error" if verdict == "blind" else "warning",
            "logger": "parline",
            "message": title,
            "fingerprint": ["parline", agent, task, dom],
            "tags": {"parline.task": task, "parline.dominant": dom,
                     "parline.verdict": verdict, "gen_ai.agent.name": agent},
            "contexts": {
                # point the issue at the span that carries most of the excess
                "trace": {"trace_id": span.get("trace_id"),
                          "span_id": L.top_span or span.get("span_id"),
                          "op": "gen_ai.invoke_agent"},
                "parline": {
                    "task": task, "verdict": verdict,
                    "actual": _money(L.cost_paid), "par": _money(par.cost) if par else "n/a",
                    "par_ci_90": f"{_money(par.lo)} .. {_money(par.hi)}" if par else "n/a",
                    "par_runs": par.n if par else 0,
                    "over_par": _money(L.over_par), "ratio": ratio,
                    "dominant": dom, "top_span": L.top_span,
                    "path": record.get("signature"),
                    "marks_asof": self.feed.asof,
                },
                "parline_shortfall": lines,
            },
        }
        conv = record.get("conversation_id")
        if conv:
            event["tags"]["conversation_id"] = str(conv)
        sentry_sdk.capture_event(event)

    def _conversation_total(self, conv: str, L: Ledger, verdict: str) -> Dict[str, float]:
        with self._lock:
            ct = self._conversations.get(conv) or {"spend": 0.0, "runs": 0, "blind": 0.0, "over_par": 0.0}
            ct["spend"] += L.cost_paid or 0.0
            ct["runs"] += 1
            if verdict == "blind":
                ct["blind"] += L.cost_paid or 0.0
            if L.over_par and L.over_par > 0:
                ct["over_par"] += L.over_par
            self._conversations[conv] = ct
            self._conversations.move_to_end(conv)
            while len(self._conversations) > 5000:
                self._conversations.popitem(last=False)
            return dict(ct)

    def _regression_issue(self, span: Dict[str, Any], r: Regression) -> None:
        title = (f"Spend Regression [{r.agent}/{r.task}]: spend per successful run "
                 f"{100 * r.change:+.0f}% in {r.release}")
        sentry_sdk.capture_event({
            "level": "warning",
            "logger": "parline",
            "message": title,
            "fingerprint": ["parline-regression", r.agent, r.task, r.release],
            "tags": {"parline.task": r.task, "parline.kind": "spend_regression",
                     "parline.driver": r.driver, "parline.baseline": r.baseline,
                     "gen_ai.agent.name": r.agent},
            "contexts": {
                "trace": {"trace_id": span.get("trace_id"), "span_id": span.get("span_id"),
                          "op": "gen_ai.invoke_agent"},
                "spend_regression": {
                    "release": r.release, "baseline": r.baseline,
                    "per_success_before": _money(r.per_success_before),
                    "per_success_after": _money(r.per_success_after),
                    "change": f"{100 * r.change:+.1f}%",
                    "interval_90": f"{100 * r.lo:+.1f}% .. {100 * r.hi:+.1f}%",
                    "success_rate": f"{100 * r.success_before:.0f}% -> {100 * r.success_after:.0f}%",
                    "driver": f"{r.driver} ({_money(r.driver_delta)} more per run)",
                    "runs": f"{r.n_before} -> {r.n_after}",
                },
            },
        })
