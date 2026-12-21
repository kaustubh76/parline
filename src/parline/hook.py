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
"""

from __future__ import annotations

from typing import Any

from .config import ParlineConfig
from .types import RunRecord


class Parline:
    def __init__(self, config: ParlineConfig | None = None, **overrides: Any) -> None:
        """``overrides`` are ParlineConfig fields, for one-line setup:
        ``Parline(write_cost="never", evidence={"repo-scout": {"get_latest_release"}})``."""
        raise NotImplementedError("Parline.__init__: spec 4.2")

    def __call__(self, span: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any]:
        """``before_send_span`` entry point. Returns the (possibly modified) span dict."""
        raise NotImplementedError("Parline.__call__: spec 4.2")

    # --------------------------------------------------- extension points
    def on_run(self, record: RunRecord) -> None:
        """Called after each finished run (outside the lock). Default: nothing.
        Subclass to stream records elsewhere."""

    # ------------------------------------------------------------- testing
    # Test seam: ``self._buffers`` is the per-trace LRU (an OrderedDict keyed by trace_id).
    @property
    def runs(self) -> list[RunRecord]:
        """Records seen in this process (bounded to the last 10,000)."""
        raise NotImplementedError

    def flush(self) -> None:
        """Persist par book, regression state and price cache. Call at exit."""
        raise NotImplementedError
