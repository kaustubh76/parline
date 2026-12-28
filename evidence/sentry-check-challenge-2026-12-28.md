# Sentry reconciliation: acr-rm/parline, environment `challenge`

Run log `out/runs.jsonl`, window 2026-12-27T06:58:37Z..2026-12-28T07:38:40Z, checked 2026-12-28T07:24:43+00:00.

| Check | Local log | Sentry | Result |
|---|---|---|---|
| runs repo-scout@v1 / far_over_par | 1 | 1 | pass |
| runs repo-scout@v1 / no_par_yet | 1 | 1 | pass |
| runs repo-scout@v1 / on_par | 6 | 6 | pass |
| runs repo-scout@v2 / far_over_par | 1 | 1 | pass |
| runs repo-scout@v2 / on_par | 4 | 4 | pass |
| runs repo-scout@v2 / over_par | 3 | 3 | pass |
| runs repo-scout@v3 / far_over_par | 1 | 1 | pass |
| runs repo-scout@v3 / on_par | 6 | 6 | pass |
| runs repo-scout@v3 / over_par | 1 | 1 | pass |
| sum repo-scout@v1 / parline.c.bloat | -2.1723e-05 | -2.1723e-05 | pass |
| sum repo-scout@v1 / parline.c.detour | -3.2831e-05 | -3.2831e-05 | pass |
| sum repo-scout@v1 / parline.c.failure | 0.0 | 0.0 | pass |
| sum repo-scout@v1 / parline.c.provider | 0.0 | 0.0 | pass |
| sum repo-scout@v1 / parline.c.waste | 0.0 | 0.0 | pass |
| sum repo-scout@v1 / parline.cost.actual | 0.000442804 | 0.000442804 | pass |
| sum repo-scout@v2 / parline.c.bloat | 8.7347e-05 | 8.7347e-05 | pass |
| sum repo-scout@v2 / parline.c.detour | 0.000127229 | 0.000127229 | pass |
| sum repo-scout@v2 / parline.c.failure | 0.0 | 0.0 | pass |
| sum repo-scout@v2 / parline.c.provider | 0.0 | 0.0 | pass |
| sum repo-scout@v2 / parline.c.waste | 0.0 | 0.0 | pass |
| sum repo-scout@v2 / parline.cost.actual | 0.000735692 | 0.000735692 | pass |
| sum repo-scout@v3 / parline.c.bloat | 7.3018e-05 | 7.3018e-05 | pass |
| sum repo-scout@v3 / parline.c.detour | 7.6784e-05 | 7.6784e-05 | pass |
| sum repo-scout@v3 / parline.c.failure | 0.0 | 0.0 | pass |
| sum repo-scout@v3 / parline.c.provider | 0.0 | 0.0 | pass |
| sum repo-scout@v3 / parline.c.waste | 0.0 | 0.0 | pass |
| sum repo-scout@v3 / parline.cost.actual | 0.000756224 | 0.000756224 | pass |
| hidden tool failures | 1 | 1 | pass (failed outcome, span status ok (Sentry counts these as successes)) |
| blind-spend issue events | 0 | 0 | pass |
| over-par issue events | 2 | 2 | pass |
| conversations listed | 6 | 6 | pass |
| over_par issue PARLINE-3 opens on the run's top span | span b33b172e7f035a1e | span b33b172e7f035a1e (gen_ai.chat) | pass (trace f6c5134993854ef9b0312378e59d5f73) |

Issues in the window:

- PARLINE-3: 2 events, [repo-scout/release_lookup] 2.2x par: $0.000089 over par, mostly extra turns beyond par

Cost in Sentry vs the provider's bill (observation; spec 11 check 3, Appendix C question 2):

| Release | Model spans | Billed spans | Sentry cost, billed spans | Bill | Sentry cost, all spans | Log cost_actual | Reading |
|---|---|---|---|---|---|---|---|
| repo-scout@v1 | 20 | 0 | - | - | $0.000000 | $0.000443 | no billed spans: Sentry's cost is its own estimate |
| repo-scout@v2 | 27 | 0 | - | - | $0.000000 | $0.000736 | no billed spans: Sentry's cost is its own estimate |
| repo-scout@v3 | 27 | 0 | - | - | $0.000000 | $0.000756 | no billed spans: Sentry's cost is its own estimate |
