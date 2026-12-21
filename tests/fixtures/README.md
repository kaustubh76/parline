# Test fixtures

| File | What | Origin |
|---|---|---|
| `resolver_names.json` | 41 raw model strings → expected catalog id, plus strings that must be refused | Verified against the bundled 2026-12-20 snapshot by the prototype resolver |
| `runs_small.jsonl` | 120 run records (40 × v1/v2/v3) for statement and CLI tests | **Synthetic**, from `tools/make_fixture_runs.py` (seeded). v3 → v2 raises spend per success; v1 → v3 lowers it. Never quote these numbers. |

The price snapshot itself lives in `src/parline/data/snapshot.json` (real OpenRouter data).
