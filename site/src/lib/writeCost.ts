/**
 * Which of Sentry's own `gen_ai.cost.*` fields Parline writes on a model span (ADR-0004).
 * Port of `Parline._sentry_cost`'s decision; proven against write_cost_table.json, which
 * site_data.py writes by calling the real method (see writeCost.test.ts).
 */

export type WriteCostMode = "never" | "billed_only" | "market";
export type PaidBasis = "billed" | "host_price" | "none";
export type CostBasis = "billed" | "host_price" | "market_mid_equivalent";

export interface WriteCostCase {
  mode: WriteCostMode;
  /** The app or an integration already set gen_ai.cost.total_tokens. */
  existingCost: boolean;
  /** What Parline knows about what the call really cost. */
  paidBasis: PaidBasis;
  /** The span's model name is an exact catalog id, so Sentry prices it itself. */
  sentryPricesModel: boolean;
}

export interface WriteCostDecision {
  writes: boolean;
  basis: CostBasis | null;
  /** Why, in one sentence, for the inspector. */
  reason: string;
}

export const WRITE_COST_FIELDS = [
  "gen_ai.cost.input_tokens",
  "gen_ai.cost.output_tokens",
  "gen_ai.cost.total_tokens",
  "parline.cost.basis",
] as const;

export function decideWriteCost(c: WriteCostCase): WriteCostDecision {
  if (c.mode === "never") {
    return { writes: false, basis: null, reason: "write_cost=\"never\": Sentry's cost fields are left alone." };
  }
  if (c.existingCost) {
    return { writes: false, basis: null, reason: "A cost is already on the span: Parline never overwrites it." };
  }
  if (c.paidBasis === "billed") {
    return { writes: true, basis: "billed", reason: "The provider returned a bill: that is what the call cost." };
  }
  if (c.mode === "billed_only") {
    return { writes: false, basis: null, reason: "No bill, and billed_only writes only real bills. Parline's market view stays in parline.*." };
  }
  if (c.sentryPricesModel) {
    return { writes: false, basis: null, reason: "Sentry prices this model itself, so market mode leaves it alone." };
  }
  if (c.paidBasis === "host_price") {
    return { writes: true, basis: "host_price", reason: "The serving host is known: its price is written, labelled host_price." };
  }
  return { writes: true, basis: "market_mid_equivalent", reason: "Sentry cannot price this model: the market mid is written, labelled as an equivalent." };
}
