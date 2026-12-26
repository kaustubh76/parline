/**
 * The hero's field of runs (tools/site_data.py, runs_field.json: generated, or with --from a
 * collection's real runs, as source.kind says) whose
 * ledgers the browser re-computes at whatever par the user drags to, with the same
 * buildLedger that ledger_golden.json proves equal to the Python. runs_field_golden.json
 * proves it again on these very runs, at 0.6x, 1x and 1.6x par (field.test.ts).
 */
import raw from "../data/runs_field.json";
import type { DataSource } from "./data";
import {
  buildLedger, classifyRun, COMPONENTS, issueFor, type Issue, type Ledger, type ParInput, type Step, type Verdict,
} from "./ledger";
import type { Component } from "./money";
import { AGENT, isPlayState, MAX_USD, TASK, type PlayState } from "./playground";

export type RunKind = "clean" | "retry" | "detour" | "bloat" | "pricier" | "broken";

export const RUN_KIND_LABEL: Record<RunKind, string> = {
  clean: "clean run",
  retry: "retry storm",
  detour: "detour",
  bloat: "bloated calls",
  pricier: "pricier host",
  broken: "broken path",
};

export interface FieldRun {
  index: number;
  kind: RunKind;
  broken: boolean;
  durationS: number;
  steps: Step[];
}

export interface FieldPar {
  cost: number;
  lo: number;
  hi: number;
  calls: number;
  durationS: number;
  n: number;
}

export interface Field {
  source: DataSource;
  par: FieldPar;
  runs: FieldRun[];
}

type RawStep = ["c", number | null, number | null] | ["t", number, string];   // mid null: unpriced
interface RawField {
  source: DataSource;
  par: { cost: number; lo: number; hi: number; calls: number; duration_s: number; n: number };
  tools: string[];
  runs: { kind: RunKind; broken: boolean; duration_s: number; steps: RawStep[] }[];
}

const pad = (i: number) => String(i).padStart(2, "0");

/** Step i starts at i and ends at i + 0.5, with span id c/t + two digits: exactly what
 * site_data's _Timeline writes, so top_span matches the Python by id. */
export function decodeSteps(steps: readonly RawStep[], tools: readonly string[]): Step[] {
  return steps.map((s, i): Step => {
    if (s[0] === "c") return { kind: "chat", span_id: `c${pad(i)}`, start: i, end: i + 0.5, mid: s[1], paid: s[2] };
    const name = tools[s[1]];
    if (name === undefined) throw new Error(`runs_field: unknown tool index ${s[1]}`);
    return { kind: "tool", span_id: `t${pad(i)}`, start: i, end: i + 0.5, name, outcome: s[2] };
  });
}

export function decodeField(data: RawField): Field {
  return {
    source: data.source,
    par: {
      cost: data.par.cost, lo: data.par.lo, hi: data.par.hi, calls: data.par.calls,
      durationS: data.par.duration_s, n: data.par.n,
    },
    runs: data.runs.map((r, index) => ({
      index, kind: r.kind, broken: r.broken, durationS: r.duration_s, steps: decodeSteps(r.steps, data.tools),
    })),
  };
}

export const FIELD: Field = decodeField(raw as unknown as RawField);

export function parAt(cost: number, par: FieldPar): ParInput {
  return { cost, calls: par.calls, duration_s: par.durationS, provisional: false };
}

export interface Segment {
  cause: Component;
  /** Height in dollars, drawn above the par line (or the whole bar for a blind run). */
  value: number;
}

export interface FieldRow {
  run: FieldRun;
  ledger: Ledger;
  verdict: Verdict;
  issue: Issue | null;
  /** What the run cost (paid where known, else market). */
  actual: number;
  /** Money Parline holds against this run: over par if positive (a blind run: all of it). */
  excess: number;
  /** The excess split by its positive causes, scaled to add up to `excess` exactly. */
  segments: Segment[];
  /** Negative causes worth more than a fifth of the net: the bar gets a hatch, the tooltip
   * gives the signed split. */
  mixed: boolean;
}

export function evaluateRun(run: FieldRun, parCost: number, par: FieldPar = FIELD.par): FieldRow {
  const p = parAt(parCost, par);
  const ledger = buildLedger(run.steps, p, run.broken, run.durationS);
  const verdict = classifyRun(ledger, run.broken);
  const issue = issueFor(ledger, p, run.broken, { agent: AGENT, task: TASK });
  const actual = ledger.cost_actual ?? 0;
  const excess = Math.max(0, ledger.over_par ?? 0);
  let segments: Segment[] = [];
  let mixed = false;
  if (excess > 0) {
    const parts = COMPONENTS.map((cause) => ({ cause, v: ledger.components[cause] ?? 0 }));
    const positive = parts.filter((x) => x.v > 0);
    const sumPos = positive.reduce((a, x) => a + x.v, 0);
    const sumNeg = parts.filter((x) => x.v < 0).reduce((a, x) => a - x.v, 0);
    segments = sumPos > 0 ? positive.map((x) => ({ cause: x.cause, value: (x.v / sumPos) * excess })) : [];
    mixed = sumNeg > 0.2 * excess;
  }
  return { run, ledger, verdict, issue, actual, excess, segments, mixed };
}

export function evaluateField(parCost: number, field: Field = FIELD): FieldRow[] {
  return field.runs.map((run) => evaluateRun(run, parCost, field.par));
}

export interface FieldSummary {
  runs: number;
  onPar: number;
  overPar: number;
  farOverPar: number;
  blind: number;
  /** Runs Parline would open a Sentry issue for. */
  issues: number;
  /** Sum of every run's excess. */
  excess: number;
  /** Each cause summed over the runs with an excess: adds up to `excess` exactly, and a cause
   * can be negative (calls cheaper than par per call show up as negative bloat). */
  byCause: Record<Component, number>;
}

export function summarize(rows: readonly FieldRow[]): FieldSummary {
  const byCause = Object.fromEntries(COMPONENTS.map((c) => [c, 0])) as Record<Component, number>;
  const s: FieldSummary = { runs: rows.length, onPar: 0, overPar: 0, farOverPar: 0, blind: 0, issues: 0, excess: 0, byCause };
  for (const r of rows) {
    if (r.verdict === "on_par") s.onPar += 1;
    else if (r.verdict === "over_par") s.overPar += 1;
    else if (r.verdict === "far_over_par") s.farOverPar += 1;
    else if (r.verdict === "blind") s.blind += 1;
    if (r.issue) s.issues += 1;
    if (r.excess > 0) {
      s.excess += r.excess;
      for (const c of COMPONENTS) byCause[c] += r.ledger.components[c] ?? 0;
    }
  }
  return s;
}

/** The run, ready to load into the ledger playground at the par it was looked at with. */
export function toPlayState(run: FieldRun, parCost: number, par: FieldPar = FIELD.par): PlayState | null {
  const state = {
    steps: run.steps.map((s) =>
      s.kind === "chat"
        ? { id: s.span_id, kind: "chat" as const, mid: s.mid ?? 0, paid: s.paid }
        : { id: s.span_id, kind: "tool" as const, name: s.name, outcome: s.outcome },
    ),
    parCost: Math.min(MAX_USD, Math.max(0, Number(parCost.toPrecision(6)))),
    parCalls: par.calls,
    provisional: false,
    broken: run.broken,
  };
  return isPlayState(state) ? state : null;
}
