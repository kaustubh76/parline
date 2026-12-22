import { describe, expect, it } from "vitest";
import { DEMO, DETECTOR, demoModel, heroTrace, MARKET } from "./data";

describe("generated data has the shapes the site reads", () => {
  it("market: the demo model first, every venue priced", () => {
    expect(demoModel().id).toBe(MARKET.demo_model);
    for (const m of MARKET.models) {
      expect(m.venues.length).toBe(m.endpoints);
      for (const v of m.venues) {
        expect(v.p_in).toBeGreaterThan(0);
        expect(v.p_out).toBeGreaterThan(0);
      }
    }
  });

  it("demo: the hero trace has an agent span, model calls and tool calls", () => {
    const ops = new Set(heroTrace().spans.map((s) => s.op));
    expect(ops).toContain("gen_ai.invoke_agent");
    expect(ops).toContain("gen_ai.chat");
    expect(ops).toContain("gen_ai.execute_tool");
    expect(DEMO.trace_set.source.label).toBeTruthy();
    expect(DEMO.statement_set.statements.length).toBeGreaterThan(0);
  });

  it("the hero trace shows a failure Sentry records as ok", () => {
    const hidden = heroTrace().spans.filter(
      (s) => s.op === "gen_ai.execute_tool" && s.status === "ok" && s.attributes["parline.failed"] === true,
    );
    expect(hidden.length).toBeGreaterThan(0);
  });

  it("detector: rates are fractions", () => {
    for (const r of DETECTOR.rows) {
      expect(r.fired_final).toBeGreaterThanOrEqual(0);
      expect(r.fired_final).toBeLessThanOrEqual(1);
    }
  });
});
