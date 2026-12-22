/**
 * Ports of parline.detect.issues formatters: `money`, `ratio_text`, `pct`, `CAUSE_PHRASES`.
 * Proven equal to Python by money_golden.json (see money.test.ts).
 */
import { cause_phrases } from "../data/money_golden.json";
import { formatFixed } from "./py";

const MINUS = "\u2212";

export type Component = "failure" | "waste" | "detour" | "bloat" | "provider";

export const CAUSE_PHRASES: Readonly<Record<Component, string>> = cause_phrases;

/** `$0.0021`; `$1.23` at or above one dollar; `−$0.0004`; two significant digits below a
 * tenth of a cent (`$0.00042`), so cheap calls never read as `$0.0000`. */
export function money(usd: number): string {
  if (!Number.isFinite(usd)) return "n/a";
  const sign = usd < 0 ? MINUS : "";
  const x = Math.abs(usd);
  let body: string;
  if (x >= 1) {
    body = formatFixed(x, 2, { grouping: true });
  } else if (x >= 0.001 || x === 0) {
    body = formatFixed(x, 4);
  } else {
    const decimals = -Math.floor(Math.log10(x)) + 1;
    body = formatFixed(x, decimals).replace(/0+$/, "");
  }
  return `${sign}$${body}`;
}

/** `1.7x` */
export function ratioText(r: number): string {
  return `${formatFixed(r, 1)}x`;
}

/** `+37%`, `−47%`, `+∞%`. */
export function pct(change: number): string {
  if (change === Infinity) return "+\u221e%";
  if (change === -Infinity) return `${MINUS}\u221e%`;
  const text = `${formatFixed(change * 100, 0, { plus: true })}%`;
  return text.startsWith("-") ? MINUS + text.slice(1) : text;
}
