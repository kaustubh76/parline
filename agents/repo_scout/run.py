"""Collection runner.

    python -m agents.repo_scout.run --release v2 --runs 40
    python -m agents.repo_scout.run --release v1 --offline --rounds 2
    python -m agents.repo_scout.run --release v3 --runs 12 --hook none   # baseline, no Parline

Sets sentry release ``repo-scout@{release}``, environment from SENTRY_ENVIRONMENT,
traces_sample_rate 1.0, before_send_span=Parline(evidence={"repo-scout": EVIDENCE_TOOLS}).
Calls sentry_sdk.flush() and Parline.flush() at the end. Prints one summary line
per run: qid, verdict, path verdict, cost, ratio.

Refuses to start (exit 1) if: SENTRY_DSN unset (unless --offline), release unknown,
or out/runs.jsonl already holds runs for this release and --append was not given.
"""

from __future__ import annotations

from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
