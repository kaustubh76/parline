"""Parline: par and shortfall accounting for AI agent runs, on top of Sentry Agent Tracing.

Sentry shows what an agent run cost. Parline says what it *should* have cost
(par, from the agent's own clean runs), what the tokens cost on the open market
(median across hosts), and where every dollar above par went (failure, waste,
detour, bloat, provider). Then it raises issues a team can act on, including a
Spend Regression issue per release.
"""

from .config import ParlineConfig
from .hook import Parline

__all__ = ["Parline", "ParlineConfig"]
__version__ = "0.0.1"
