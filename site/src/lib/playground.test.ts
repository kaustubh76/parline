import { describe, expect, it } from "vitest";
import raw from "../data/ledger_golden.json";
import type { Issue, Verdict } from "./ledger";
import { evaluate, isPlayState, PRESETS, presetState, waterfall } from "./playground";
import { decodeState, encodeState } from "./shareState";

interface GoldenCase {
  name: string;
  expected: { verdict: Verdict; over_par: number | null; dominant: string; waste_calls: number; issue: Issue | null; components: Record<string, number> };
}
const golden = raw as unknown as { cases: GoldenCase[] };

describe("presets reproduce the Python golden cases", () => {
  it.each(PRESETS.map((p) => [p.label, p] as const))("%s", (_label, p) => {
    const g = golden.cases.find((c) => c.name === p.golden);
    expect(g, `golden case ${p.golden}`).toBeDefined();
    if (!g) return;
    const e = evaluate(p.make());
    expect(e.verdict).toBe(g.expected.verdict);
    expect(e.ledger.dominant).toBe(g.expected.dominant);
    expect(e.ledger.waste_calls).toBe(g.expected.waste_calls);
    expect(e.issue).toEqual(g.expected.issue);
    if (g.expected.over_par !== null) expect(e.ledger.over_par).toBeCloseTo(g.expected.over_par, 12);
  });
});

describe("evaluate", () => {
  it("marks the spec's waste call and explains why no issue opened", () => {
    const s = presetState("appendix-a");
    const e = evaluate(s);
    expect([...e.waste]).toEqual([s.steps[2]?.id]); // the turn between the two failed lookups
    expect(e.ledger.top_span).toBe(s.steps[2]?.id);
    expect(e.quiet).toMatch(/below the 2.0× issue threshold/);
  });

  it("never raises on a provisional par", () => {
    const e = evaluate({ ...presetState("retry-storm"), provisional: true });
    expect(e.issue).toBeNull();
    expect(e.quiet).toMatch(/provisional/);
  });
});

describe("waterfall", () => {
  it("climbs from par through the causes to actual", () => {
    const e = evaluate(presetState("appendix-a"));
    const bars = waterfall(e.ledger, false);
    expect(bars?.map((b) => b.key)).toEqual(["par", "failure", "waste", "detour", "bloat", "provider", "actual"]);
    const last = bars?.at(-2);
    expect(last?.to).toBeCloseTo(e.ledger.cost_actual ?? 0, 12); // the steps land exactly on actual
  });

  it("steps down for a negative part", () => {
    const e = evaluate(presetState("fewer-turns"));
    expect(waterfall(e.ledger, false)?.find((b) => b.key === "detour")?.kind).toBe("down");
  });

  it("starts from zero for a broken run: all of it is failure", () => {
    const e = evaluate(presetState("blind"));
    const bars = waterfall(e.ledger, true);
    expect(bars?.[0]?.kind).toBe("muted");
    expect(bars?.find((b) => b.key === "failure")?.to).toBeCloseTo(e.ledger.cost_actual ?? 0, 12);
  });
});

describe("share links", () => {
  it("round-trip a state", () => {
    const s = presetState("retry-storm");
    expect(decodeState(encodeState(s), isPlayState)).toEqual(s);
  });

  it("reject what the playground cannot show", () => {
    const s = presetState("clean");
    const bad = [
      { ...s, parCost: -1 },
      { ...s, steps: [...s.steps, { id: "x", kind: "tool", name: "rm -rf", outcome: "ok" }] },
      { ...s, steps: Array.from({ length: 30 }, (_, i) => ({ id: `c${i}`, kind: "chat", mid: 0.001, paid: null })) },
      { ...s, steps: [s.steps[0], s.steps[0]] },
      { ...s, broken: "yes" },
    ];
    for (const b of bad) expect(isPlayState(b)).toBe(false);
  });
});
