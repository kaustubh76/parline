/**
 * Pure helpers for drawing a demo trace (X-ray scanner, span story, span inspector).
 */
import type { AttrValue, DemoSpan, DemoTrace } from "./data";
import { COMPONENTS, issueFor, type Issue, type Ledger } from "./ledger";
import type { Component } from "./money";

export interface TraceRow {
  span: DemoSpan;
  depth: number;
  /** Position in which this span reaches Sentry: SDK 3.x streams spans as they end. */
  arrival: number;
}

/** Depth-first tree order (children by start), each row tagged with its arrival order. */
export function traceRows(trace: DemoTrace): TraceRow[] {
  const byParent = new Map<string | null, DemoSpan[]>();
  const ids = new Set(trace.spans.map((s) => s.span_id));
  for (const s of trace.spans) {
    const parent = s.parent_span_id && ids.has(s.parent_span_id) ? s.parent_span_id : null;
    const list = byParent.get(parent) ?? [];
    list.push(s);
    byParent.set(parent, list);
  }
  for (const list of byParent.values()) list.sort((a, b) => a.start_ms - b.start_ms || a.end_ms - b.end_ms);
  const arrival = new Map(
    [...trace.spans]
      .sort((a, b) => a.end_ms - b.end_ms || a.start_ms - b.start_ms)
      .map((s, i) => [s.span_id, i] as const),
  );
  const rows: TraceRow[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const s of byParent.get(parent) ?? []) {
      rows.push({ span: s, depth, arrival: arrival.get(s.span_id) ?? 0 });
      walk(s.span_id, depth + 1);
    }
  };
  walk(null, 0);
  return rows;
}

export type SpanKind = "agent" | "chat" | "tool" | "http" | "other";

export function spanKind(op: string): SpanKind {
  if (op === "gen_ai.invoke_agent") return "agent";
  if (op === "gen_ai.chat") return "chat";
  if (op === "gen_ai.execute_tool") return "tool";
  if (op === "http.client") return "http";
  return "other";
}

/** A short, readable span name: drops the API host and the model's vendor prefix. */
export function shortName(span: DemoSpan): string {
  return span.name
    .replace(/https?:\/\/api\.github\.com/, "")
    .replace(/^chat [^/\s]+\//, "chat ")
    .replace(/\/releases\/latest$/, "/releases/latest");
}

export const num = (v: AttrValue | undefined): number | null => (typeof v === "number" ? v : null);
export const str = (v: AttrValue | undefined): string | null => (typeof v === "string" ? v : null);

/** A tool call that failed while its span says ok: what Sentry alone cannot see. */
export function isHiddenFailure(span: DemoSpan): boolean {
  return spanKind(span.op) === "tool" && span.status === "ok" && span.attributes["parline.failed"] === true;
}

export interface LedgerParts {
  actual: number;
  par: number;
  parts: { cause: Component; usd: number }[];
  /** All parts are ≥ 0, so they can be drawn stacked on top of par. */
  stackable: boolean;
}

/** The agent span's ledger as written by the hook (parline.par, parline.c.*). */
export function ledgerParts(agent: DemoSpan): LedgerParts | null {
  const a = agent.attributes;
  const actual = num(a["parline.cost.actual"]);
  const par = num(a["parline.par"]);
  if (actual === null || par === null) return null;
  const parts = COMPONENTS.map((cause) => ({ cause, usd: num(a[`parline.c.${cause}`]) ?? 0 }));
  return {
    actual,
    par,
    parts: parts.filter((p) => p.usd !== 0),
    stackable: parts.every((p) => p.usd >= 0),
  };
}

const isComponent = (v: string | null): v is Component => v !== null && (COMPONENTS as readonly string[]).includes(v);

/** The ledger the hook wrote onto an agent span (parline.*), read back into Ledger form. */
export function agentLedger(agent: DemoSpan, trace: DemoTrace): Ledger | null {
  const a = agent.attributes;
  const actual = num(a["parline.cost.actual"]);
  const mid = num(a["parline.cost.mid"]);
  if (actual === null || mid === null) return null;
  const components = Object.fromEntries(COMPONENTS.map((c) => [c, num(a[`parline.c.${c}`]) ?? 0])) as Record<Component, number>;
  const dominant = str(a["parline.dominant"]);
  const chats = trace.spans.filter((s) => spanKind(s.op) === "chat");
  const priced = chats.filter((s) => num(s.attributes["parline.cost.mid"]) !== null).length;
  return {
    cost_mid: mid,
    cost_actual: actual,
    provider: components.provider,
    par: num(a["parline.par"]),
    over_par: num(a["parline.over_par.usd"]),
    ratio: num(a["parline.ratio"]),
    components,
    dominant: isComponent(dominant) ? dominant : "none",
    top_span: str(a["parline.top_span"]) ?? "",
    priced_calls: priced,
    unpriced_calls: chats.length - priced,
    waste_calls: 0,
    duration_over_s: num(a["parline.duration_over_par_s"]),
  };
}

export interface DemoIssue {
  /** The issue the hook raised for this run (null: none, e.g. par still provisional). */
  raised: Issue | null;
  /** The issue the same run would raise once par is firm (n >= 5 clean runs). */
  withFirmPar: Issue | null;
  provisional: boolean;
  n: number | null;
}

/** What Parline's issue rule (issueFor, proven equal to the Python) says about a demo run. */
export function demoIssue(agent: DemoSpan, trace: DemoTrace): DemoIssue | null {
  const ledger = agentLedger(agent, trace);
  const par = num(agent.attributes["parline.par"]);
  if (!ledger || par === null) return null;
  const provisional = agent.attributes["parline.par.provisional"] === true;
  const broken = str(agent.attributes["parline.verdict"]) === "blind";
  const rule = {
    agent: str(agent.attributes["gen_ai.agent.name"]) ?? trace.release.split("@")[0] ?? "agent",
    task: str(agent.attributes["parline.task"]) ?? "default",
  };
  const parInput = { cost: par, calls: 0, duration_s: 0, provisional };
  return {
    raised: issueFor(ledger, parInput, broken, rule),
    withFirmPar: issueFor(ledger, { ...parInput, provisional: false }, broken, rule),
    provisional,
    n: num(agent.attributes["parline.par.n"]),
  };
}
