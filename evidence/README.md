# Evidence

Every number in the submission post comes from a file in this folder (spec 14.5, 18). Only
the data collection is kept here: 40 runs per release of Repo Scout against real services,
Sentry environment `challenge`. Pilot, wiring and spike runs are kept out on purpose: their
numbers must never appear in the post (spec 14.4).

| File | What it is | Written by |
|---|---|---|
| `collection-<date>/runs.jsonl` | one line per run: path, verdict, cost, par, over-par split, trace and span ids | the Parline hook, copied by `make evidence TAG=collection` |
| `collection-<date>/par.json` | the par book: clean runs per agent and task | the Parline hook |
| `collection-<date>/regressions.json` | Spend Regression state, including which releases fired | the Parline hook |
| `collection-<date>/statement.txt` | the v1 → v3 statement: spend per success with its 90% interval | `make evidence` (`parline statement`) |
| `collection-<date>/hosts.txt` | the host scorecard: what each host would have charged for the same tokens | `make evidence` (`parline hosts`) |
| `collection-<date>/post-numbers.md` | every number the post uses, with its source, and the story check | `make numbers DIR=evidence/collection-<date>` |
| `sentry-check-challenge-<date>.{md,json}` | the local log reconciled with what Sentry stored, and Sentry's cost against the bill | `tools/sentry_check.py --env challenge` |

To check a number: open `post-numbers.md`, find the placeholder, and follow its source. The
statement can be regenerated from the run log alone:

```bash
python -m parline.report.cli statement --jsonl evidence/collection-<date>/runs.jsonl \
       --from repo-scout@v1 --to repo-scout@v3
```

`make numbers` fails if that output no longer matches `statement.txt`.
