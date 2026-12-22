/**
 * Pure helpers for drawing a demo trace (hero TraceStream, span inspector).
 */
import type { AttrValue, DemoSpan, DemoTrace } from "./data";
import { COMPONENTS } from "./ledger";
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
