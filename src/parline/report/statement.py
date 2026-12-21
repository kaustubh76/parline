"""The release statement (spec 6.10): a plain-text P&L of agent spend between two releases.

Input: out/runs.jsonl (local log) — or the Sentry Explore API (optional, later).
Output, fixed layout (golden-file test in tests/unit/test_statement.py):

    PARLINE STATEMENT  repo-scout  v1 → v3  (prices as of <asof>)
    runs              40 → 40
    success           75% → 92%
    spend/success     $0.00253 → $0.00165   −34.9%  (90%: −43% to −26%)
    shortfall/run     failure  waste  detour  bloat  provider
       v1             ...
       v3             ...
    top paths v3      pp_… healthy 31  ·  pp_… degraded 6  · ...
    biggest mover     waste −$0.00041/run

Never print a number without its sample size. Never print a % change without its interval.

Definitions (the same everywhere in Parline):
* success = the run's path was not broken (it delivered something);
* spend = cost_actual (billed or host price where known, else market mid);
* spend per success = spend ÷ successes; a release with no success has none (∞);
* blind share = (failure + waste) ÷ spend: money that bought nothing.
The change interval is a percentile bootstrap that resamples runs within each
release (B = 1,000, 90%), seeded from the releases compared: same log, same text.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .. import conventions as C
from ..detect.issues import money, pct
from ..detect.regression import bootstrap_change, spend_per_success
from ..pricing.mark import median
from ..types import RunRecord

ALPHA = 0.10
NO_INTERVAL = "no interval: a side has no priced success"
_REQUIRED = {f.name for f in dataclasses.fields(RunRecord)
             if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
_KNOWN = {f.name for f in dataclasses.fields(RunRecord)}


class NoData(ValueError):
    """A requested release has no runs for this agent."""


class RunLog(list[RunRecord]):
    """The parsed log, remembering how many lines could not be read (shown in the footer)."""
    skipped: int = 0


def load_runs(path: str) -> list[RunRecord]:
    """Parse the JSONL log; skip malformed lines but count them (printed in the footer)."""
    runs = RunLog()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or not row.keys() >= _REQUIRED:
                    raise ValueError("not a run record")
                runs.append(RunRecord(**{k: v for k, v in row.items() if k in _KNOWN}))
            except (ValueError, TypeError):
                runs.skipped += 1
    return runs


def cost_of(r: RunRecord) -> float | None:
    return r.cost_actual if r.cost_actual is not None else r.cost_mid


def succeeded(r: RunRecord) -> bool:
    return r.path_verdict != "broken"


# ------------------------------------------------------------------ summaries
@dataclass(frozen=True)
class Summary:
    release: str
    runs: int
    priced: int
    successes: int
    spend: float
    per_success: float | None
    over_par: float
    blind_share: float | None
    median_ratio: float | None
    ratio_n: int
    per_run: dict[str, float]          # mean shortfall component per priced run

    @property
    def success_rate(self) -> float:
        return self.successes / self.runs if self.runs else 0.0


def summarize(release: str, runs: Sequence[RunRecord]) -> Summary:
    priced = [r for r in runs if cost_of(r) is not None]
    spend = sum(cost_of(r) or 0.0 for r in priced)
    ratios = [r.ratio for r in runs if r.ratio is not None and math.isfinite(r.ratio)]
    lost = sum((r.components.get("failure", 0.0) or 0.0) + (r.components.get("waste", 0.0) or 0.0)
               for r in priced)
    return Summary(
        release=release, runs=len(runs), priced=len(priced),
        successes=sum(succeeded(r) for r in runs), spend=spend,
        per_success=spend_per_success([cost_of(r) or 0.0 for r in priced],
                                      [succeeded(r) for r in priced]),
        over_par=sum(max(0.0, r.over_par) for r in priced if r.over_par is not None),
        blind_share=lost / spend if spend > 0 else None,
        median_ratio=median(ratios) if ratios else None, ratio_n=len(ratios),
        per_run={c: (sum(r.components.get(c, 0.0) or 0.0 for r in priced) / len(priced)
                     if priced else 0.0) for c in C.COMPONENTS},
    )


@dataclass(frozen=True)
class Change:
    point: float
    lo: float
    hi: float

    @property
    def significant(self) -> bool:
        return self.lo > 0 or self.hi < 0

    def text(self) -> str:
        verdict = "significant" if self.significant else "not significant"
        return f"{pct(self.point)}  (90%: {pct(self.lo)} to {pct(self.hi)}, {verdict})"


@dataclass(frozen=True)
class Comparison:
    agent: str
    a: Summary
    b: Summary
    change: Change | None              # None when either side has no priced run with a success
    by_task: list[tuple[str, Summary, Summary, Change | None]]
    top_paths: list[tuple[int, str, str, str]]
    asof: str | None
    skipped: int


def _change(a: Sequence[RunRecord], b: Sequence[RunRecord], b_resamples: int,
            seed: str) -> Change | None:
    pa = [(cost_of(r) or 0.0, succeeded(r)) for r in a if cost_of(r) is not None]
    pb = [(cost_of(r) or 0.0, succeeded(r)) for r in b if cost_of(r) is not None]
    if not pa or not pb or not any(ok for _, ok in pa):
        return None
    return Change(*bootstrap_change(pa, pb, b_resamples, ALPHA, seed))


def compare(runs: Iterable[RunRecord], agent: str, from_release: str, to_release: str,
            bootstrap: int = 1000) -> Comparison:
    mine = [r for r in runs if r.agent == agent]
    a = [r for r in mine if r.release == from_release]
    b = [r for r in mine if r.release == to_release]
    missing = [rel for rel, rs in ((from_release, a), (to_release, b)) if not rs]
    if missing:
        have = sorted({str(r.release) for r in mine})
        raise NoData(f"no runs of {agent} for {', '.join(missing)} "
                     f"(have: {', '.join(have) or 'none'})")
    seed = f"statement|{agent}|{from_release}|{to_release}"
    by_task = []
    for task in sorted({r.task for r in a} | {r.task for r in b}):
        ta = [r for r in a if r.task == task]
        tb = [r for r in b if r.task == task]
        by_task.append((task, summarize(from_release, ta), summarize(to_release, tb),
                        _change(ta, tb, bootstrap, f"{seed}|{task}") if ta and tb else None))
    paths = Counter((r.path_id, r.path_verdict, r.signature) for r in b)
    asofs = sorted({str(r.extra.get("prices_asof")) for r in a + b if r.extra.get("prices_asof")})
    return Comparison(
        agent=agent, a=summarize(from_release, a), b=summarize(to_release, b),
        change=_change(a, b, bootstrap, seed), by_task=by_task,
        top_paths=[(n, pid, verdict, sig) for (pid, verdict, sig), n in paths.most_common(4)],
        asof=", ".join(asofs) if asofs else None,
        skipped=getattr(runs, "skipped", 0),
    )


# ------------------------------------------------------------------ rendering
def _sps(s: Summary, short: bool = False) -> str:
    if s.per_success is not None:
        return money(s.per_success)
    return "∞" if short else "∞ (no success)"


def _share(x: float | None) -> str:
    return f"{x:.0%}" if x is not None else "n/a"


def render(runs: Iterable[RunRecord], agent: str, from_release: str, to_release: str,
           bootstrap: int = 1000) -> str:
    """The statement text. Deterministic for the same input (seeded bootstrap)."""
    return render_comparison(compare(runs, agent, from_release, to_release, bootstrap))


def render_comparison(cmp: Comparison) -> str:
    a, b = cmp.a, cmp.b
    w = max(len(a.release), len(b.release), 14)
    row = f"{{:<22}}{{:>{w}}}  {{:>{w}}}   {{}}"
    lines = [
        f"PARLINE STATEMENT  {cmp.agent}  {a.release} → {b.release}"
        f"  (prices as of {cmp.asof or 'unknown'})",
        "",
        row.format("", a.release, b.release, "change"),
        row.format("runs", a.runs, b.runs, ""),
        row.format("success", f"{a.successes} ({a.success_rate:.0%})",
                   f"{b.successes} ({b.success_rate:.0%})", "success = path not broken"),
        row.format("spend", money(a.spend), money(b.spend),
                   f"over {a.priced} → {b.priced} priced runs"),
        row.format("spend/success", _sps(a), _sps(b),
                   cmp.change.text() if cmp.change else NO_INTERVAL),
        row.format("over par (excess)", money(a.over_par), money(b.over_par), ""),
        row.format("blind share", _share(a.blind_share), _share(b.blind_share),
                   "(failure + waste) / spend"),
        row.format("median ratio to par",
                   f"{a.median_ratio:.2f}x (n={a.ratio_n})" if a.median_ratio else "n/a",
                   f"{b.median_ratio:.2f}x (n={b.ratio_n})" if b.median_ratio else "n/a", ""),
        "",
        "shortfall per priced run" + "".join(f"{c:>11}" for c in C.COMPONENTS),
    ]
    for s in (a, b):
        lines.append(f"  {s.release:<22}" + "".join(f"{money(s.per_run[c]):>11}"
                                                    for c in C.COMPONENTS) + f"   (n={s.priced})")
    mover = max(C.COMPONENTS, key=lambda c: (abs(b.per_run[c] - a.per_run[c]),
                                             -C.COMPONENTS.index(c)))
    delta = b.per_run[mover] - a.per_run[mover]
    lines += ["", f"biggest mover         {mover} {'+' if delta >= 0 else ''}{money(delta)}/run "
                  f"(n={a.priced} → {b.priced})", "", "by task"]
    for task, ta, tb, ch in cmp.by_task:
        lines.append(f"  {task:<20}{ta.runs:>4} runs {ta.success_rate:>4.0%} ok "
                     f"{_sps(ta, True):>10}/success  →{tb.runs:>4} runs {tb.success_rate:>4.0%} ok "
                     f"{_sps(tb, True):>10}/success   " + (ch.text() if ch else NO_INTERVAL))
    lines += ["", f"top paths in {b.release} (of {b.runs} runs)"]
    for n, pid, verdict, sig in cmp.top_paths:
        lines.append(f"  {n:>4}  {verdict:<9} {pid}  {sig}")
    lines += ["", f"log: {a.runs + b.runs} runs compared"
                  + (f"; {cmp.skipped} malformed lines skipped" if cmp.skipped else "")]
    return "\n".join(lines) + "\n"
