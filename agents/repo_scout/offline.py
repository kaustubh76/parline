"""Offline fixtures: a fake GitHub (httpx.MockTransport) and scripted model plans per release.

Purpose: wiring checks and integration tests. Each release gets a plan that
exercises its expected path shape (spec 8.4):
* v1: guess repo → 200 with {"message":"Not Found"} ×3 → search → release → answer
* v2: search → readme (stale version) → answer        (ungrounded_answer)
* v3: search → release → answer                        (healthy)
plus one crash plan and one budget-exhausted plan.

The fake GitHub serves: two real-looking repos, a Not Found body for anything else,
a 403 secondary-rate-limit body on every 7th search call (deterministic).
"""

from __future__ import annotations

import httpx


def github_transport() -> httpx.MockTransport:
    raise NotImplementedError


def plans() -> dict[str, list[object]]:
    """release → list of Scripted plans (each a list of ChatResult)."""
    raise NotImplementedError
