# ADR-0004: Parline writes Sentry's `gen_ai.cost.*` fields only from a real bill by default

Status: accepted · Date: 2026-12-21

## Context
Sentry computes cost for models it knows. For models it does not know, cost is
zero. Parline can compute a market price for many of them and could write it
into `gen_ai.cost.*`, making Sentry's cost panels non-zero.

That would put an estimate in a field users read as "what we paid". For a local
model, what you paid is electricity, not the market price.

## Decision
`write_cost` default `"billed_only"`: write `gen_ai.cost.*` only when the span
carries a provider-billed amount (`parline.billed_usd`). `"market"` additionally
writes market-equivalent cost for unpriced models, labelled with
`parline.cost.basis = market_mid_equivalent`. `"never"` writes nothing.
Parline's own numbers always go in `parline.*` attributes.

## Consequences
+ Sentry's cost fields stay true; Parline never invents a bill.
+ Teams who want market-equivalent cost in Sentry's panels opt in explicitly.
− With local models and the default, Sentry's cost panel stays at zero; the
  Parline attributes carry the market view.

Verified on sentry.io, 2026-12-21 (spec section 11, check 3): Sentry keeps an app-written
numeric `gen_ai.cost.total_tokens` on a model it cannot price, so `write_cost="market"`
does fill its cost panels. The default stays `"billed_only"`, for the reason above.

Observed 2026-12-22 for a model Sentry *does* price (`qwen/qwen3.8-27b`, 566 unbilled model
spans in the wiring project): Sentry's own `gen_ai.cost.total_tokens` totals 2.27× Parline's
market mid in every release. The spike's single call gave the same picture: Sentry $0.00102,
market mid $0.00046. Sentry's figure is a list-price estimate, not what a run was billed,
which is why Parline writes the provider's bill into that field when there is one. Whether
Sentry *keeps* an app-written billed cost on a model it prices (Appendix C question 2) is
recorded by `tools/sentry_check.py` as the "cost observation" on the pilot's real, billed
runs.

Answered 2026-12-22 (Appendix C question 2; `evidence/sentry-check-wiring-llm-2026-12-22.md`):
**Sentry keeps the billed cost.** 36 runs of the real model (OpenRouter bills on every call)
went through the hook into the wiring project. On all 100 billed model spans, Sentry's
`sum(gen_ai.cost.total_tokens)` equals the provider's bill to the last digit, per release.
So with the default `billed_only`, Sentry's own cost panels show what was actually billed,
and Parline's market view stays in `parline.*`.

