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

import argparse
import sys
import time
from collections import Counter
from collections.abc import Sequence

from ..accounting.par import ParBook
from ..config import FeedConfig, ParConfig
from ..detect.issues import money, pct
from ..pricing.feed import PriceFeed
from .hosts import scorecard
from .statement import NoData, compare, load_runs, render_comparison

EXIT_OK, EXIT_BAD_INPUT, EXIT_NO_DATA, EXIT_GATE = 0, 1, 2, 3
DEFAULT_MODEL = "qwen/qwen3.8-27b"


class _UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:            # type: ignore[override]
        raise _UsageError(f"{self.prog}: {message}")


def _parser() -> argparse.ArgumentParser:
    p = _Parser(prog="parline", description="Par and shortfall reports from the Parline run log.")
    sub = p.add_subparsers(dest="cmd", required=True, parser_class=_Parser)

    s = sub.add_parser("statement", help="spend per success between two releases")
    s.add_argument("--jsonl", default="out/runs.jsonl")
    s.add_argument("--from", dest="from_release", required=True)
    s.add_argument("--to", dest="to_release", required=True)
    s.add_argument("--agent", help="agent name (default: the only agent in the log)")
    s.add_argument("--bootstrap", type=int, default=1000)
    s.add_argument("--fail-above", type=float, metavar="RISE",
                   help="exit 3 if the interval's lower bound exceeds this rise (0.15 = +15%%)")

    h = sub.add_parser("hosts", help="host scorecard for your real token mix")
    h.add_argument("--jsonl", default="out/runs.jsonl")
    h.add_argument("--model", help=f"market model id (default: the log's main model, else "
                                    f"{DEFAULT_MODEL})")
    h.add_argument("--snapshot", help="price snapshot (default: the bundled one)")

    b = sub.add_parser("par", help="print the par book")
    b.add_argument("--path", default="out/par.json")

    r = sub.add_parser("prices", help="refresh live prices into the cache")
    r.add_argument("--refresh", nargs="+", required=True, metavar="MODEL")
    r.add_argument("--cache", default="out/prices.json")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except _UsageError as exc:
        print(exc, file=sys.stderr)
        return EXIT_BAD_INPUT
    try:
        if args.cmd == "statement":
            return _statement(args)
        if args.cmd == "hosts":
            return _hosts(args)
        if args.cmd == "par":
            return _par(args)
        return _prices(args)
    except OSError as exc:
        print(f"parline: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT


def _statement(args: argparse.Namespace) -> int:
    runs = load_runs(args.jsonl)
    agents = sorted({r.agent for r in runs})
    agent = args.agent or (agents[0] if len(agents) == 1 else None)
    if agent is None:
        print(f"parline: several agents in the log ({', '.join(agents) or 'none'}); "
              "pass --agent", file=sys.stderr)
        return EXIT_BAD_INPUT if agents else EXIT_NO_DATA
    try:
        cmp = compare(runs, agent, args.from_release, args.to_release, args.bootstrap)
    except NoData as exc:
        print(f"parline: {exc}", file=sys.stderr)
        return EXIT_NO_DATA
    sys.stdout.write(render_comparison(cmp))
    if args.fail_above is not None and cmp.change is not None and cmp.change.lo > args.fail_above:
        print(f"\nGATE: spend per success rose by at least {pct(cmp.change.lo)} (90% lower bound) "
              f"> {pct(args.fail_above)}", file=sys.stderr)
        return EXIT_GATE
    return EXIT_OK


def _hosts(args: argparse.Namespace) -> int:
    runs = load_runs(args.jsonl)
    models = Counter(r.extra.get("model_id") for r in runs if r.extra.get("model_id"))
    model = args.model or (models.most_common(1)[0][0] if models else DEFAULT_MODEL)
    feed = PriceFeed(FeedConfig(snapshot_path=args.snapshot, cache_path=None))
    sys.stdout.write(scorecard(runs, feed, str(model)))
    return EXIT_OK


def _par(args: argparse.Namespace) -> int:
    book = ParBook(ParConfig(path=args.path)).snapshot()
    if not book:
        print(f"no par yet in {args.path}")
        return EXIT_NO_DATA
    print(f"{'agent/task':<34}{'n':>5}{'par':>11}   {'90% interval':<23}{'calls':>6}{'secs':>7}")
    for key, p in sorted(book.items()):
        flag = "  provisional" if p["provisional"] else ("  pinned" if p["pinned"] else "")
        print(f"{key:<34}{p['n']:>5}{money(p['cost']):>11}   "
              f"{money(p['lo']) + ' .. ' + money(p['hi']):<23}{p['calls']:>6.1f}"
              f"{p['duration_s']:>7.1f}{flag}")
    return EXIT_OK


def _prices(args: argparse.Namespace) -> int:
    feed = PriceFeed(FeedConfig(live=True, cache_path=args.cache))
    snapshot_asof = PriceFeed(FeedConfig(cache_path=None)).asof
    started = time.time()
    feed.refresh(args.refresh, wait=True)
    live = 0
    for model in args.refresh:
        q = feed.quote(model)
        if q is None:
            print(f"{model:<40} unknown model")
            continue
        # live = fetched by this refresh, not merely different from the snapshot: an old
        # cached quote is not a successful refresh
        fetched = feed.fetched_at(model)
        is_live = fetched is not None and fetched >= started
        live += is_live
        source = (f"live {q.asof}" if is_live
                  else f"refresh failed; cached {q.asof}" if q.asof != snapshot_asof
                  else "refresh failed; snapshot fallback")
        p_in = sorted(v.p_in for v in q.venues)[len(q.venues) // 2] * 1e6
        p_out = sorted(v.p_out for v in q.venues)[len(q.venues) // 2] * 1e6
        print(f"{model:<40} {len(q.venues):>3} venues  median ${p_in:.3f}/M in, ${p_out:.3f}/M out"
              f"  ({source})")
    return EXIT_OK if live == len(args.refresh) else EXIT_BAD_INPUT


if __name__ == "__main__":
    raise SystemExit(main())
