import { describe, expect, it } from "vitest";
import goldenRaw from "../data/runs_field_golden.json";
import { evaluateField, evaluateRun, FIELD, summarize, toPlayState } from "./field";
import { COMPONENTS, type Issue, type Verdict } from "./ledger";
import { evaluate } from "./playground";

interface Expected {
  cost_mid: number; cost_actual: number | null; provider: number; par: number | null;
  over_par: number | null; ratio: number | null; components: Record<string, number>;
  dominant: string; top_span: string; priced_calls: number; unpriced_calls: number;
  waste_calls: number; duration_over_s: number | null; verdict: Verdict; issue: Issue | null;
}
const golden = goldenRaw as unknown as { scales: number[]; par_cost: number; expected: Record<string, Expected>[] };

const close = (a: number | null, b: number | null) => {
  if (a === null || b === null) return a === b;
  return Math.abs(a - b) <= 1e-12 * Math.max(1, Math.abs(b));
};
const scaleKey = (k: number) => (Number.isInteger(k) ? k.toFixed(1) : String(k));

describe("the hero's field of runs", () => {
  it("decodes every run its golden covers, with a firm par", () => {
    expect(FIELD.runs.length).toBeGreaterThan(0);
    expect(FIELD.runs).toHaveLength(golden.expected.length);
    expect(FIELD.par.cost).toBe(golden.par_cost);
    expect(FIELD.par.lo).toBeLessThanOrEqual(FIELD.par.cost);
    expect(FIELD.par.hi).toBeGreaterThanOrEqual(FIELD.par.cost);
    expect(["synthetic", "real"]).toContain(FIELD.source.kind);
  });

  it.runIf(FIELD.source.kind === "synthetic")("generated: 120 runs, par a ParBook over the clean ones", () => {
    expect(FIELD.runs).toHaveLength(120);
    expect(FIELD.par.n).toBe(FIELD.runs.filter((r) => r.kind === "clean").length);
  });

  it.runIf(FIELD.source.kind === "real")("real: the badge counts exactly the runs shown", () => {
    expect(FIELD.source.runs).toBe(FIELD.runs.length);
    expect(FIELD.source.environment).toBe("challenge");
  });

  for (const k of golden.scales) {
    it(`re-computes Parline's ledger, verdict and issue for every run at ${k}x par`, () => {
      const parCost = golden.par_cost * k;
      FIELD.runs.forEach((run, i) => {
        const e = golden.expected[i]?.[scaleKey(k)];
        if (!e) throw new Error(`no golden for run ${i} at ${k}`);
        const row = evaluateRun(run, parCost);
        const l = row.ledger;
        for (const key of ["cost_mid", "cost_actual", "provider", "par", "over_par", "ratio", "duration_over_s"] as const) {
          expect(close(l[key], e[key]), `run ${i} ${key}: ${l[key]} vs ${e[key]}`).toBe(true);
        }
        for (const [c, v] of Object.entries(e.components)) {
          expect(close(l.components[c as keyof typeof l.components] ?? null, v), `run ${i} ${c}`).toBe(true);
        }
        expect(l.dominant).toBe(e.dominant);
        expect(l.top_span).toBe(e.top_span);
        expect(l.waste_calls).toBe(e.waste_calls);
        expect(row.verdict).toBe(e.verdict);
        expect(row.issue).toEqual(e.issue);
      });
    });
  }

  it("every bar's segments add up to exactly what is drawn above the line", () => {
    for (const k of golden.scales) {
      for (const row of evaluateField(golden.par_cost * k)) {
        const sum = row.segments.reduce((a, s) => a + s.value, 0);
        if (row.excess > 0) expect(Math.abs(sum - row.excess)).toBeLessThan(1e-12);
        else expect(row.segments).toEqual([]);
        if (row.run.broken) {
          expect(row.segments.map((s) => s.cause)).toEqual(["failure"]);
          expect(close(row.excess, row.actual)).toBe(true); // blind: every cent counts
        }
      }
    }
  });

  it("the summary is exact: causes add up to the excess, and counts match the verdicts", () => {
    for (const k of golden.scales) {
      const rows = evaluateField(golden.par_cost * k);
      const s = summarize(rows);
      const causes = COMPONENTS.reduce((a, c) => a + s.byCause[c], 0);
      expect(Math.abs(causes - s.excess)).toBeLessThan(1e-12);
      const verdicts = golden.expected.map((e) => e[scaleKey(k)]?.verdict);
      expect(s.onPar).toBe(verdicts.filter((v) => v === "on_par").length);
      expect(s.overPar).toBe(verdicts.filter((v) => v === "over_par").length);
      expect(s.farOverPar).toBe(verdicts.filter((v) => v === "far_over_par").length);
      expect(s.blind).toBe(verdicts.filter((v) => v === "blind").length);
      expect(s.issues).toBe(golden.expected.filter((e) => e[scaleKey(k)]?.issue).length);
    }
  });

  it("par set too generously turns bloat negative, and the summary says so", () => {
    const s = summarize(evaluateField(golden.par_cost * 1.6));
    expect(s.byCause.bloat).toBeLessThan(0);
  });

  it("any run loads into the playground and gets the same ledger there", () => {
    for (const run of FIELD.runs) {
      const state = toPlayState(run, FIELD.par.cost);
      expect(state, `run ${run.index}`).not.toBeNull();
      if (!state) continue;
      const there = evaluate(state).ledger;
      const here = evaluateRun(run, FIELD.par.cost).ledger;
      expect(close(there.cost_actual, here.cost_actual)).toBe(true);
      expect(there.dominant).toBe(here.dominant);
      for (const c of COMPONENTS) expect(close(there.components[c] ?? null, here.components[c] ?? null), c).toBe(true);
    }
  });
});
