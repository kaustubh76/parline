/**
 * The command palette's vocabulary and its ranking. Pure, so it is tested on its own.
 *
 * Ranking, best first: the label starts with the query; a word in the label starts with it;
 * the label contains it; a keyword matches it; the query's letters appear in order in the
 * label (a subsequence, with tighter runs scoring higher). Ties go to the label where the match
 * comes earlier ("ci gate" is word 3 of "Run the CI gate" but word 4 of "Release statement and
 * CI gate", so the action wins), then to the commands' order.
 */
import type { LucideIcon } from "lucide-react";

export interface Command {
  id: string;
  /** Section heading in the palette ("Go to", "Playground", "Do", "Settings"). */
  group: string;
  label: string;
  /** A short note on the right of the row. */
  hint?: string;
  /** Other words people might type for it. */
  keywords?: readonly string[];
  icon: LucideIcon;
  run: () => void;
}

export interface Ranked {
  command: Command;
  score: number;
  /** Indices in the label that matched the query, for highlighting. */
  hits: number[];
}

const range = (from: number, n: number) => Array.from({ length: n }, (_, i) => from + i);
const isWordStart = (s: string, i: number) => i === 0 || !/[a-z0-9]/i.test(s[i - 1] ?? "");

interface Match {
  score: number;
  hits: number[];
  /** Where in the label the match starts; the tie-break. A keyword-only match counts as 0. */
  at: number;
}

function score(label: string, keywords: readonly string[], q: string): Match | null {
  const l = label.toLowerCase();
  if (l.startsWith(q)) return { score: 100, hits: range(0, q.length), at: 0 };
  for (let i = l.indexOf(q); i >= 0; i = l.indexOf(q, i + 1)) {
    if (isWordStart(l, i)) return { score: 80, hits: range(i, q.length), at: i };
  }
  const at = l.indexOf(q);
  if (at >= 0) return { score: 60, hits: range(at, q.length), at };
  if (keywords.some((k) => k.toLowerCase().includes(q))) return { score: 50, hits: [], at: 0 };
  // subsequence: every query letter, in order (spaces in the query are skipped)
  const hits: number[] = [];
  let from = 0;
  for (const ch of q) {
    if (ch === " ") continue;
    const i = l.indexOf(ch, from);
    if (i < 0) return null;
    hits.push(i);
    from = i + 1;
  }
  const first = hits[0] ?? 0;
  const last = hits[hits.length - 1] ?? 0;
  const spread = last - first + 1 - hits.length; // letters skipped between the first and last hit
  return { score: Math.max(1, 40 - spread), hits, at: first };
}

export function rank(commands: readonly Command[], query: string): Ranked[] {
  const q = query.trim().toLowerCase();
  if (!q) return commands.map((command) => ({ command, score: 0, hits: [] }));
  const out: (Ranked & { at: number; order: number })[] = [];
  commands.forEach((command, order) => {
    const s = score(command.label, command.keywords ?? [], q);
    if (s) out.push({ command, score: s.score, hits: s.hits, at: s.at, order });
  });
  out.sort((a, b) => b.score - a.score || a.at - b.at || a.order - b.order);
  return out.map(({ command, score: sc, hits }) => ({ command, score: sc, hits }));
}

/** Commands in their groups, groups in the order they first appear. */
export function grouped(ranked: readonly Ranked[]): { group: string; items: Ranked[] }[] {
  const groups = new Map<string, Ranked[]>();
  for (const r of ranked) {
    const list = groups.get(r.command.group) ?? [];
    list.push(r);
    groups.set(r.command.group, list);
  }
  return [...groups].map(([group, items]) => ({ group, items }));
}

/** Ask a section to do something (the palette's "Run the CI gate", for one). */
export const COMMAND_EVENT = "parline:command";

export function sendCommand(name: string): void {
  window.dispatchEvent(new CustomEvent<string>(COMMAND_EVENT, { detail: name }));
}

/** Scroll to a section and put keyboard focus on its heading, so a jump lands somewhere. */
export function goToSection(id: string, smooth = true): void {
  const el = document.getElementById(id);
  if (!el) return;
  el.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" });
  window.history.replaceState(null, "", `#${id}`);
  const heading = el.querySelector<HTMLElement>("h1, h2");
  if (heading) {
    if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: true });
  }
}
