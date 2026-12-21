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
"""

from __future__ import annotations

from collections.abc import Iterable

from ..types import RunRecord


def load_runs(path: str) -> list[RunRecord]:
    """Parse the JSONL log; skip malformed lines but count them (printed in the footer)."""
    raise NotImplementedError


def render(runs: Iterable[RunRecord], agent: str, from_release: str, to_release: str,
           bootstrap: int = 1000) -> str:
    """The statement text. Deterministic for the same input (seeded bootstrap)."""
    raise NotImplementedError("statement.render")
