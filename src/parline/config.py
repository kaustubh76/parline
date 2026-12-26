"""Configuration with the defaults from spec section 7. Complete (a contract).

Every knob has one home here. Modules receive the relevant sub-config; they
never read environment variables themselves.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from . import conventions as C

WriteCost = Literal["never", "billed_only", "market"]

# fn(tool_name, parsed_result, span_attributes) -> outcome or None (fall through)
ToolClassifier = Callable[[str, object, Mapping[str, object]], str | None]


@dataclass(frozen=True)
class FeedConfig:
    live: bool = False                 # snapshot by default: reproducible numbers
    ttl_s: int = 3600
    snapshot_path: str | None = None   # None = bundled parline/data/snapshot.json
    cache_path: str | None = "out/prices.json"
    timeout_s: float = 20.0


@dataclass(frozen=True)
class ParConfig:
    min_runs: int = 5
    window: int = 200
    bootstrap: int = 400
    alpha: float = 0.10                # 90% interval
    path: str | None = "out/par.json"
    # "agent/task" -> {"cost": ..., "calls": ..., "duration_s": ...}
    pinned: Mapping[str, Mapping[str, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class RegressionConfig:
    enabled: bool = True
    confirm_runs: int = 30             # first look; also the minimum baseline size
    check_every: int = 10              # later looks
    min_rise: float = 0.15             # lower bound of the interval must exceed +15%
    bootstrap: int = 600
    alpha: float = 0.10
    window: int = 200
    path: str | None = "out/regressions.json"


@dataclass(frozen=True)
class ResolverConfig:
    threshold: float = 0.6
    aliases: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ParlineConfig:
    write_cost: WriteCost = "billed_only"
    over_par_issue_ratio: float = 2.0
    on_par_ratio: float = 1.25
    blind_spend_issues: bool = True
    path_issues: bool = False          # motifs stay attributes; money issues are the product
    task_attr: str = "parline.task"
    default_task: str = "default"
    evidence: Mapping[str, set[str]] = field(default_factory=dict)      # agent -> tool names
    classifiers: Mapping[str, ToolClassifier] = field(default_factory=dict)
    # a run whose last model call only asks for these tools handed off (=>handoff), not ran
    # out of steps (=>budget)
    handoff_prefixes: tuple[str, ...] = C.HANDOFF_PREFIXES
    local_log: str | None = "out/runs.jsonl"
    max_traces: int = 2000
    max_conversations: int = 5000
    feed: FeedConfig = field(default_factory=FeedConfig)
    par: ParConfig = field(default_factory=ParConfig)
    regression: RegressionConfig = field(default_factory=RegressionConfig)
    resolver: ResolverConfig = field(default_factory=ResolverConfig)

    def for_tests(self, tmpdir: str) -> ParlineConfig:
        """Same config with every file path moved under ``tmpdir`` (tests never touch out/)."""
        from dataclasses import replace
        return replace(
            self,
            local_log=f"{tmpdir}/runs.jsonl",
            feed=replace(self.feed, cache_path=None),
            par=replace(self.par, path=f"{tmpdir}/par.json"),
            regression=replace(self.regression, path=f"{tmpdir}/regressions.json"),
        )


DEFAULT = ParlineConfig()

__all__ = ["ParlineConfig", "FeedConfig", "ParConfig", "RegressionConfig", "ResolverConfig",
           "WriteCost", "ToolClassifier", "DEFAULT"]
