"""Host scorecard: for the tokens you actually used, what each host would have charged.

Per model: venue, cost of your real token mix at that venue, vs mid, vs what you
paid, quantization, uptime. Sorted by cost. Flags: the host you used, the best
host, and hosts whose quantization differs from the one you used (cheaper is not
equivalent: say so in the output, do not hide it).
"""

from __future__ import annotations

from collections.abc import Iterable

from ..pricing.feed import PriceFeed
from ..types import RunRecord


def scorecard(runs: Iterable[RunRecord], feed: PriceFeed, model_id: str) -> str:
    raise NotImplementedError("hosts.scorecard")
