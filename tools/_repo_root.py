"""Put the repository root on ``sys.path``, so a tool run as ``python tools/x.py`` can
import the demo agent (``agents.repo_scout``), which the wheel does not ship.

Import it before any ``agents`` import: ``import _repo_root  # noqa: F401``.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
