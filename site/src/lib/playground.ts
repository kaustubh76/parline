/**
 * The ledger playground's model: editable steps, presets, share links and the waterfall's
 * geometry. Every number shown comes from buildLedger/classifyRun/issueFor (ledger.ts),
 * which are proven equal to Parline's Python; presets are checked against the golden cases
 * of the same name (playground.test.ts).
 */
import {
  buildLedger, classifyRun, COMPONENTS, FAILED_OUTCOMES, issueFor, OUTCOMES, wasteCalls,
  type Issue, type Ledger, type Outcome, type ParInput, type Step, type Verdict,
} from "./ledger";
import type { Component } from "./money";

export const TOOLS = ["get_latest_release", "search_repos", "get_readme", "search_issues"] as const;
export type Tool = (typeof TOOLS)[number];

export type PlayStep =
  | { id: string; kind: "chat"; mid: number; paid: number | null }
  | { id: string; kind: "tool"; name: Tool; outcome: Outcome };

export interface PlayState {
  steps: PlayStep[];
  parCost: number;
  parCalls: number;
  provisional: boolean;
  broken: boolean;
}

export const AGENT = "repo-scout";
export const TASK = "release_lookup";
export const MAX_STEPS = 24;
export const MAX_USD = 1;

let counter = 0;
export const newId = (prefix: string) => `${prefix}${(counter++).toString(36)}${Math.random().toString(36).slice(2, 6)}`;

const chat = (mid: number, paid: number | null = null): PlayStep => ({ id: newId("c"), kind: "chat", mid, paid });
const tool = (name: Tool, outcome: Outcome = "ok"): PlayStep => ({ id: newId("t"), kind: "tool", name, outcome });

export interface Preset {
  id: string;
  label: string;
  hint: string;
  /** The ledger_golden.json case this preset reproduces. */
  golden: string;
  make: () => PlayState;
}

const base = { parCost: 0.003, parCalls: 3, provisional: false, broken: false };

export const PRESETS: Preset[] = [
  {
    id: "appendix-a", label: "v1 guessing", golden: "appendix_a",
    hint: "The spec's worked example: two guessed repo names 404, a search, then the answer.",
    make: () => ({ ...base, steps: [
      chat(0.001), tool("get_latest_release", "notfound"), chat(0.001), tool("get_latest_release", "notfound"),
      chat(0.0012), tool("search_repos"), chat(0.001), tool("get_latest_release"), chat(0.001),
    ] }),
  },
  {
    id: "clean", label: "Clean run", golden: "clean_on_par",
    hint: "Search, look up, answer: exactly par.",
    make: () => ({ ...base, steps: [chat(0.001), tool("search_repos"), chat(0.001), tool("get_latest_release"), chat(0.001)] }),
  },
  {
    id: "retry-storm", label: "Retry storm", golden: "retry_storm",
    hint: "Rate-limited five times; each retry turn is waste.",
    make: () => ({ ...base, steps: [
      chat(0.001),
      ...Array.from({ length: 5 }, () => [tool("get_latest_release", "ratelimit"), chat(0.0011)]).flat(),
      tool("get_latest_release"), chat(0.001),
    ] }),
  },
  {
    id: "pricier-host", label: "Pricier host", golden: "pricier_host",
    hint: "A clean path served by a host at ~3× the market mid.",
    make: () => ({ ...base, steps: [
      chat(0.001, 0.0031), tool("search_repos"), chat(0.001, 0.0029), tool("get_latest_release"), chat(0.001, 0.003),
    ] }),
  },
  {
    id: "blind", label: "Blind spend", golden: "blind_spend",
    hint: "The path broke (answered without data): the whole cost bought nothing.",
    make: () => ({ ...base, broken: true, steps: [chat(0.001), tool("search_repos"), chat(0.001), tool("get_latest_release"), chat(0.001)] }),
  },
  {
    id: "fewer-turns", label: "Fewer, bigger turns", golden: "negative_detour",
    hint: "Two turns instead of three, but fatter prompts: detour goes negative, bloat positive.",
    make: () => ({ ...base, steps: [chat(0.0016), tool("get_latest_release"), chat(0.0018)] }),
  },
];

export const DEFAULT_PRESET = "appendix-a";

export function presetState(id: string): PlayState {
  const p = PRESETS.find((x) => x.id === id) ?? PRESETS[0];
  if (!p) throw new Error("no presets");
  return p.make();
}

/** Ledger steps in time order: one second apart, as the user arranged them. */
export function toSteps(state: PlayState): Step[] {
  return state.steps.map((s, i) =>
    s.kind === "chat"
      ? { kind: "chat", span_id: s.id, start: i, end: i + 0.5, mid: s.mid, paid: s.paid }
      : { kind: "tool", span_id: s.id, start: i, end: i + 0.5, name: s.name, outcome: s.outcome },
  );
}

export function toPar(state: PlayState): ParInput {
  return { cost: state.parCost, calls: state.parCalls, duration_s: 0, provisional: state.provisional };
}

export interface Evaluation {
  ledger: Ledger;
  verdict: Verdict;
  issue: Issue | null;
  /** Ids of chat steps the ledger counts as waste. */
  waste: Set<string>;
  /** Why no issue was raised, when none was. */
  quiet: string | null;
}

export function evaluate(state: PlayState): Evaluation {
  const steps = toSteps(state);
  const par = toPar(state);
  const ledger = buildLedger(steps, par, state.broken, 0);
  const verdict = classifyRun(ledger, state.broken);
  const issue = issueFor(ledger, par, state.broken, { agent: AGENT, task: TASK });
  const waste = state.broken ? new Set<string>() : new Set(wasteCalls(steps).map((s) => s.span_id));
  let quiet: string | null = null;
  if (!issue) {
    if (ledger.priced_calls === 0) quiet = "No priced model call: nothing is known about cost.";
    else if (state.provisional) quiet = "Par is provisional (fewer than 5 clean runs): it is reported, never used to raise issues.";
    else if (verdict === "on_par") quiet = "The run is on par.";
    else if (ledger.ratio !== null) quiet = `${ledger.ratio.toFixed(2)}× par is below the 2.0× issue threshold: visible in Explore, nobody is paged.`;
  }
  return { ledger, verdict, issue, waste, quiet };
}

// ------------------------------------------------------------------ share links
const isNum = (v: unknown, lo: number, hi: number): v is number =>
  typeof v === "number" && Number.isFinite(v) && v >= lo && v <= hi;
const isId = (v: unknown): v is string => typeof v === "string" && /^[a-z0-9]{1,16}$/.test(v);

function isStep(v: unknown): v is PlayStep {
  if (typeof v !== "object" || v === null) return false;
  const s = v as Record<string, unknown>;
  if (!isId(s.id)) return false;
  if (s.kind === "chat") return isNum(s.mid, 0, MAX_USD) && (s.paid === null || isNum(s.paid, 0, MAX_USD));
  if (s.kind === "tool")
    return (TOOLS as readonly unknown[]).includes(s.name) && (OUTCOMES as readonly unknown[]).includes(s.outcome);
  return false;
}

export function isPlayState(v: unknown): v is PlayState {
  if (typeof v !== "object" || v === null) return false;
  const s = v as Record<string, unknown>;
  return (
    Array.isArray(s.steps) && s.steps.length <= MAX_STEPS && s.steps.every(isStep) &&
    new Set(s.steps.map((x) => x.id)).size === s.steps.length &&
    isNum(s.parCost, 0, MAX_USD) && isNum(s.parCalls, 0, 50) &&
    typeof s.provisional === "boolean" && typeof s.broken === "boolean"
  );
}

// ------------------------------------------------------------------ waterfall
export interface WaterfallBar {
  key: "par" | Component | "actual";
  label: string;
  /** Bar spans [from, to] in USD; equal ends for a zero part. */
  from: number;
  to: number;
  value: number;
  kind: "total" | "up" | "down" | "zero" | "muted";
}

/** Par, then each cause added in tie order, then actual. Negative parts step down. */
export function waterfall(ledger: Ledger, broken: boolean): WaterfallBar[] | null {
  if (ledger.cost_actual === null || (ledger.par === null && !broken)) return null;
  const start = broken ? 0 : ledger.par ?? 0;
  const bars: WaterfallBar[] = [
    { key: "par", label: "par", from: 0, to: start, value: ledger.par ?? 0, kind: broken ? "muted" : "total" },
  ];
  let level = start;
  for (const c of COMPONENTS) {
    const v = ledger.components[c] ?? 0;
    bars.push({ key: c, label: c, from: level, to: level + v, value: v, kind: v > 0 ? "up" : v < 0 ? "down" : "zero" });
    level += v;
  }
  bars.push({ key: "actual", label: "actual", from: 0, to: ledger.cost_actual, value: ledger.cost_actual, kind: "total" });
  return bars;
}

export const isFailed = (outcome: string) => FAILED_OUTCOMES.has(outcome);
