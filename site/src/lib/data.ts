/**
 * Typed views of the generated data (site/src/data, written by tools/site_data.py). The
 * shapes are checked at test time (data.test.ts) and on the Python side (test_site_data.py).
 */
import demoRaw from "../data/demo.json";
import detectorRaw from "../data/detector.json";
import marketRaw from "../data/market.json";
import type { Venue } from "./market";

export interface DataSource {
  environment: string;
  kind: "synthetic" | "real";
  label: string;
  runs?: number;
}

export interface MarketModel {
  id: string;
  name: string;
  endpoints: number;
  hosts: number;
  input_per_m_min: number;
  input_per_m_max: number;
  input_spread: number;
  venues: Venue[];
  marks: { tokens_in: number; tokens_out: number; mid: number; best: number; best_host: string; hosts: number }[];
}

export interface MarketData {
  source: string;
  asof: string;
  demo_model: string;
  models: MarketModel[];
}

export type AttrValue = string | number | boolean | null;

export interface DemoSpan {
  span_id: string;
  parent_span_id: string | null;
  op: string;
  name: string;
  status: string;
  start_ms: number;
  end_ms: number;
  attributes: Record<string, AttrValue>;
  output?: { type: "tool_call"; name: string; arguments: string } | { type: "text"; content: string } | null;
}

export interface DemoTrace {
  trace_id: string;
  release: string;
  verdict: string;
  question: string | null;
  spans: DemoSpan[];
}

export interface StatementGate {
  /** `parline statement --fail-above <threshold>` */
  threshold: number;
  /** Lower bound of the 90% interval of the change in spend per success. */
  lower: number | null;
  /** The CLI's exit code: 3 when lower > threshold, else 0. */
  exit: number;
  /** What the CLI prints to stderr when the gate fails. */
  stderr: string | null;
}

export interface Statement {
  from: string;
  to: string;
  text: string;
  gate: StatementGate;
}

export interface DemoData {
  trace_set: { source: DataSource; traces: DemoTrace[] };
  statement_set: {
    source: DataSource;
    releases: { release: string; runs: number }[];
    statements: Statement[];
  };
}

export interface DetectorData {
  final_config: string;
  prototype_config: string;
  setup: string;
  rows: { scenario: string; true_change: string; fired_final: number; fired_prototype: number }[];
}

export const MARKET = marketRaw as unknown as MarketData;
export const DEMO = demoRaw as unknown as DemoData;
export const DETECTOR = detectorRaw as unknown as DetectorData;

export function demoModel(): MarketModel {
  const m = MARKET.models.find((x) => x.id === MARKET.demo_model) ?? MARKET.models[0];
  if (!m) throw new Error("market.json has no models");
  return m;
}

/** The trace the hero plays: the first one (v1, far over par, hidden failures). */
export function heroTrace(): DemoTrace {
  const t = DEMO.trace_set.traces[0];
  if (!t) throw new Error("demo.json has no traces");
  return t;
}
