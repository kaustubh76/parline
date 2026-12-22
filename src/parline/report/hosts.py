"""Host scorecard: for the tokens you actually used, what each host would have charged.

Per model: venue, cost of your real token mix at that venue, vs mid, vs what you
paid, quantization, uptime. Sorted by cost. Flags: the host you used, the best
host, and hosts whose quantization differs from the one you used (cheaper is not
equivalent: say so in the output, do not hide it).

Two sections:
1. Served hosts (spec 6.10): spend per run and per *successful* run for each host
   that actually served your runs. Price per token is not the bill: a cheap host
   that breaks tool calls fails runs, and a failed run's whole spend is wasted.
2. The market for your token mix: every venue in the price feed, priced on the
   exact input/output tokens your runs used.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable

from ..detect.issues import money
from ..pricing.feed import PriceFeed
from ..pricing.mark import host_key, median, venue_cost
from ..types import RunRecord
from .statement import cost_of, succeeded

ASSUMED_INPUT_SHARE = 0.9          # only when the log predates the token split


def scorecard(runs: Iterable[RunRecord], feed: PriceFeed, model_id: str) -> str:
    runs = list(runs)
    lines = [f"PARLINE HOST SCORECARD  {model_id}  ({len(runs)} runs; prices as of {feed.asof})",
             ""]
    lines += _served(runs)
    lines += [""] + _market(runs, feed, model_id)
    return "\n".join(lines) + "\n"


def _served(runs: list[RunRecord]) -> list[str]:
    groups: dict[str, list[RunRecord]] = defaultdict(list)
    for r in runs:
        groups[r.host or "unknown"].append(r)
    rows = []
    for host, rs in groups.items():
        priced = [r for r in rs if cost_of(r) is not None]
        spend = sum(cost_of(r) or 0.0 for r in priced)
        ok_priced = sum(succeeded(r) for r in priced)     # spend/success: priced runs only
        ok = sum(succeeded(r) for r in rs)                 # success rate: every run
        rows.append((spend / ok_priced if ok_priced else float("inf"), host, len(rs), ok, spend,
                     spend / len(priced) if priced else None))
    rows.sort()
    out = ["served hosts (what your runs actually cost)",
           f"  {'host':<22}{'runs':>6}{'success':>9}{'spend/run':>12}{'spend/success':>15}"]
    for per_success, host, n, ok, _spend, per_run in rows:
        out.append(f"  {host:<22}{n:>6}{ok / n if n else 0:>9.0%}"
                   f"{money(per_run) if per_run is not None else 'n/a':>12}"
                   f"{money(per_success) if per_success != float('inf') else '∞':>15}")
    out.append("  price per token is not the bill: compare spend/success, not spend/run")
    return out


def _market(runs: list[RunRecord], feed: PriceFeed, model_id: str) -> list[str]:
    quote = feed.quote(model_id)
    if quote is None:
        return [f"market: no prices for {model_id} in the feed"]
    mine = [r for r in runs if r.extra.get("model_id") in (None, model_id)]
    split = [r for r in mine if "tokens_in" in r.extra and "tokens_out" in r.extra]
    if split:
        tin = sum(int(r.extra["tokens_in"]) for r in split)
        tout = sum(int(r.extra["tokens_out"]) for r in split)
        basis = f"your {len(split)} runs: {tin:,} input + {tout:,} output tokens"
    else:
        total = sum(r.tokens_total for r in mine)
        tin = int(total * ASSUMED_INPUT_SHARE)
        tout = total - tin
        basis = (f"{total:,} tokens from {len(mine)} runs; split unknown in this log, "
                 f"assumed {ASSUMED_INPUT_SHARE:.0%} input")
    costs = [(venue_cost(v.p_in, v.p_out, tin, tout), v) for v in quote.venues]
    mid = median([c for c, _ in costs])
    used = Counter(r.host for r in mine if r.host).most_common(1)
    used_key = host_key(used[0][0]) if used else ""
    used_quants = {v.quantization for _, v in costs if host_key(v.provider) == used_key}
    best_cost = min(c for c, _ in costs)
    out = [f"market for your token mix ({basis})",
           f"  {'venue':<22}{'cost':>10}{'vs mid':>8}  {'quant':<8}{'uptime':>7}  notes"]
    for c, v in sorted(costs, key=lambda cv: (cv[0], cv[1].provider)):
        notes = []
        if used_key and host_key(v.provider) == used_key:
            notes.append("you used this host")
        if c == best_cost:
            notes.append("cheapest")
        if used_quants and v.quantization and v.quantization not in used_quants:
            notes.append(f"different quantization ({v.quantization}): not equivalent")
        vs = f"{(c / mid - 1) * 100:+.0f}%" if mid else "n/a"
        uptime = f"{v.uptime:.0f}%" if v.uptime is not None else "n/a"
        out.append(f"  {v.provider[:21]:<22}{money(c):>10}{vs:>8}  {(v.quantization or '-'):<8}"
                   f"{uptime:>7}  {'; '.join(notes)}")
    out.append(f"  {len(costs)} venues; mid {money(mid)}")
    return out
