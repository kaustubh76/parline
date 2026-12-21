"""``parline`` command line.

    parline statement --jsonl out/runs.jsonl --from repo-scout@v1 --to repo-scout@v3
    parline hosts     --jsonl out/runs.jsonl [--model qwen/qwen3.8-27b]
    parline par       [--path out/par.json]          # print the par book
    parline prices    --refresh MODEL [MODEL ...]    # update the cache from OpenRouter

Exit codes: 0 ok · 1 bad input · 2 no data for the requested releases.
A ``statement`` with ``--fail-above 0.15`` exits 3 when spend per success rose
by more than 15% (lower bound of the interval): the CI gate.
"""

from __future__ import annotations

from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    raise NotImplementedError("cli.main")


if __name__ == "__main__":
    raise SystemExit(main())
