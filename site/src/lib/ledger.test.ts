import { describe, expect, it } from "vitest";
import raw from "../data/ledger_golden.json";
import {
  buildLedger, classifyRun, COMPONENTS, FAILED_OUTCOMES, issueFor, OUTCOMES,
  type Issue, type Ledger, type ParInput, type Step, type Verdict,
} from "./ledger";

interface Case {
  name: string;
  steps: Step[];
  par: ParInput | null;
  broken: boolean;
  duration_s: number;
  expected: Omit<Ledger, "components"> & {
    components: Record<string, number>;
    verdict: Verdict;
    issue: Issue | null;
  };
}
const golden = raw as unknown as {
  components: string[]; failed_outcomes: string[]; outcomes: string[];
  agent: string; task: string; cases: Case[];
};

const close = (a: number | null, b: number | null) => {
  if (a === null || b === null) return a === b;
  return Math.abs(a - b) <= 1e-12 * Math.max(1, Math.abs(b));
};

describe("ledger constants equal parline.conventions", () => {
  it("components, outcomes and failed outcomes", () => {
    expect([...COMPONENTS]).toEqual(golden.components);
    expect([...OUTCOMES]).toEqual(golden.outcomes);
    expect([...FAILED_OUTCOMES].sort()).toEqual(golden.failed_outcomes);
  });
});

describe("buildLedger + classifyRun + issueFor equal Python on every golden case", () => {
  it(`covers ${golden.cases.length} cases`, () => {
    expect(golden.cases.length).toBeGreaterThan(300);
  });

  it.each(golden.cases.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const ledger = buildLedger(c.steps, c.par, c.broken, c.duration_s);
    const e = c.expected;
    for (const key of ["cost_mid", "cost_actual", "provider", "par", "over_par", "ratio", "duration_over_s"] as const) {
      expect(close(ledger[key], e[key]), `${key}: ${ledger[key]} vs ${e[key]}`).toBe(true);
    }
    expect(Object.keys(ledger.components).sort()).toEqual(Object.keys(e.components).sort());
    for (const [k, v] of Object.entries(e.components)) {
      expect(close(ledger.components[k as keyof typeof ledger.components] ?? null, v), k).toBe(true);
    }
    expect(ledger.dominant).toBe(e.dominant);
    expect(ledger.top_span).toBe(e.top_span);
    expect(ledger.priced_calls).toBe(e.priced_calls);
    expect(ledger.unpriced_calls).toBe(e.unpriced_calls);
    expect(ledger.waste_calls).toBe(e.waste_calls);
    expect(classifyRun(ledger, c.broken)).toBe(e.verdict);
    expect(issueFor(ledger, c.par, c.broken, { agent: golden.agent, task: golden.task })).toEqual(e.issue);
  });
});
