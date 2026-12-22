import { describe, expect, it } from "vitest";
import table from "../data/write_cost_table.json";
import { decideWriteCost, WRITE_COST_FIELDS, type PaidBasis, type WriteCostMode } from "./writeCost";

describe("decideWriteCost equals Parline._sentry_cost (write_cost_table.json)", () => {
  it.each(table.rows.map((r) => [`${r.mode} existing=${r.existing_cost} ${r.paid_basis} sentry_prices=${r.sentry_prices_model}`, r] as const))(
    "%s",
    (_label, r) => {
      const d = decideWriteCost({
        mode: r.mode as WriteCostMode, existingCost: r.existing_cost,
        paidBasis: r.paid_basis as PaidBasis, sentryPricesModel: r.sentry_prices_model,
      });
      expect(d.writes).toBe(r.writes);
      expect(d.basis).toBe(r.basis);
      expect(d.reason.length).toBeGreaterThan(10);
      if (r.writes) expect([...r.fields].sort()).toEqual([...WRITE_COST_FIELDS].sort());
    },
  );
});
