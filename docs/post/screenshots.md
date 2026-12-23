# Screenshots for the post (spec 15.4)

Take these after the 120-run collection, from the **main project `acr-rm/parline`** with the
environment filter set to **`challenge`** and a time range covering the collection. That
range is in `evidence/sentry-check-challenge-<date>.md` ("window"). Never use the pilot,
wiring or wiring-llm environments: their numbers must not appear in the post (spec 14.4).

`<date>` is the collection's evidence date, `LOG=evidence/collection-<date>/runs.jsonl`
(written by `make evidence TAG=collection`). Every caption says what to look at (spec 18).

Set up once:

```bash
LOG=evidence/collection-<date>/runs.jsonl
S=~/.local/bin/sentry            # the authenticated Sentry CLI
```

## 1. AI Agents overview with real cost

- **Where:** Explore → Agents → **Overview**, project `parline`, environment `challenge`.
- **Show:** the cost, tokens and latency widgets plus the traces table.
- **Caption:** "Sentry's own Agents view. The cost is the amount OpenRouter billed for each
  call: Parline writes the bill into Sentry's cost field, and Sentry keeps it."

## 2. A broken run's trace, the costly span selected

- **Find it:** the most expensive broken run and the span that carried its excess. The
  "Leads" section of `evidence/collection-<date>/post-numbers.md` (`make numbers`) lists the
  top three with their `sentry trace view … -w` commands; or:
  ```bash
  jq -r 'select(.path_verdict=="broken") | [.cost_actual, .release, .trace_id, .top_span] | @tsv' "$LOG" | sort -rn | head -3
  $S trace view acr-rm/parline/<trace_id> -w
  ```
- **Show:** the waterfall, with the span whose id is `top_span` selected. In its side
  panel, pin `parline.cost.mid` and `parline.cost.paid` to the waterfall. Then select the
  agent span and show `parline.verdict`, `parline.over_par.usd`, `parline.dominant` and
  `parline.top_span`.
- **Caption:** "One failed run. The highlighted model call carried most of the money that
  bought nothing; the agent span names it in `parline.top_span`."

## 3. The Blind spend issue

- **Find it:**
  ```bash
  $S issue list acr-rm/parline --query 'logger:parline environment:challenge "blind spend"'
  $S issue view <SHORT-ID> -w
  ```
- **Show:** the title (`[repo-scout/<task>] blind spend: …`), the tags (`parline.verdict`,
  `parline.task`), the `parline` and `parline_shortfall` contexts, and the trace link.
- **Caption:** "The issue opens on the model call that cost the most, not on the run as a
  whole."

## 4. Explore: over par by cause, grouped by release

- **Where:** Explore → Traces (spans), query `span.op:gen_ai.invoke_agent`.
- **Visualize:** `sum` of `parline.c.failure`, `parline.c.waste`, `parline.c.detour`,
  `parline.c.bloat` and `parline.c.provider`. Pick each from the attribute list *as a
  number*; in typed queries it's `sum(tags[parline.c.waste,number])`. **Group by** `release`.
- **Caption:** "Where the money above par went, release by release. The five parts add up
  exactly to the total over par."

## 5. The statement and diff (terminal)

- **Run:** `make statement` (or `cat evidence/collection-<date>/statement.txt`) in a wide
  terminal with a readable font.
- **Show:** the release table, the spend-per-success line with its 90% interval, and
  "biggest mover".
- **Caption:** "Spend per *successful* run, v1 → v3, with a bootstrap interval: the number
  that decides whether a release got cheaper."

## 6. The Spend Regression issue (only if it fired)

- **Find it:**
  ```bash
  $S issue list acr-rm/parline --query 'logger:parline environment:challenge parline.kind:spend_regression'
  $S issue view <SHORT-ID> -w
  ```
- **Show:** the title (`Spend Regression [...]: spend per successful run +x% in …`) and the
  `spend_regression` context (baseline, interval, success before → after, driver).
- **Caption:** "Like Sentry's endpoint regression issue, but on spend per successful run.
  It opens on the agent span that ran the check."
- If none fired, skip this shot and say so in the post (spec 15.3).

## 7. Conversations with running totals

- **Where:** Explore → Agents → **Conversations**, environment `challenge`. Open one with
  several runs (`jq -r .conversation_id "$LOG" | sort | uniq -c | sort -rn | head -3`).
- **Show:** the Timeline tab, with the latest agent span selected so its
  `parline.conversation.spend`, `.runs`, `.blind_spend` and `.over_par` are visible.
- **Caption:** "Each run's agent span carries the conversation's running totals, including
  how much of it was blind spend."

## 8. Hidden tool failures

- **Where:** dashboard "Parline: agent spend quality"
  (https://acr-rm.sentry.io/dashboard/11171842/, saved with the `challenge` filter), widget
  "Hidden tool failures (failed outcome, span status ok)".
- **Show:** the table by `gen_ai.tool.name` and `parline.outcome`.
- **Caption:** "Tool calls Sentry counts as successes because they didn't raise, which
  actually returned GitHub's Not Found or an empty result."

## Before publishing

- Every screenshot uses environment `challenge`; check the filter bar in each one.
- No screenshot shows the DSN, an auth token, or your email address.
- Every number visible in a screenshot also appears in an `evidence/` file (spec 18).
