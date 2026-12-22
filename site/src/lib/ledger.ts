/**
 * Port of parline.accounting.ledger (spec 6.8) and the hook's issue rule, for the playground.
 *
 * Proven equal to the Python by ledger_golden.json, which site_data.py writes by running the
 * real `build`, `classify_run`, `blind_spend_event` and `over_par_event` over the spec's
 * worked example, edge cases and 300 seeded random runs (see ledger.test.ts). Sums use
 * CPython 3.12's float summation and rounding is Python's, so results match to the bit.
 *
 * Notation, as in ledger.py, for a run with priced model calls c_1..c_k:
 *   A = Σ mid_j, V = Σ (paid_j − mid_j) over calls with a paid price, actual = A + V.
 *   Broken: failure = actual, every other component 0.
 *   Otherwise, with par P over n_P calls, p = P / n_P:
 *     waste W = Σ mid of model calls between a failed tool call and a retry of that tool
 *     detour D = (k − |waste| − n_P) × p
 *     bloat B = (A − W) − P − D
 *     provider = V
 *   W + D + B + V = actual − P = over_par.
 */
import { CAUSE_PHRASES, type Component, money, ratioText } from "./money";
import { pyRound, pySum } from "./py";

export const COMPONENTS: readonly Component[] = ["failure", "waste", "detour", "bloat", "provider"];

export const OUTCOMES = [
  "ok", "empty", "notfound", "ratelimit", "denied", "invalid", "timeout", "error",
] as const;
export type Outcome = (typeof OUTCOMES)[number];
export const FAILED_OUTCOMES: ReadonlySet<string> = new Set(OUTCOMES.filter((o) => o !== "ok"));

export const ON_PAR_RATIO = 1.25;
export const FAR_OVER_PAR_RATIO = 2.0;
export const OVER_PAR_ISSUE_RATIO = 2.0;

const PICO = 12;

export interface ChatStep {
  kind: "chat";
  span_id: string;
  start: number;
  end: number;
  /** Market-mid cost; null = the call could not be priced. */
  mid: number | null;
  /** Billed cost or the serving host's price; null = unknown. */
  paid: number | null;
}

export interface ToolStep {
  kind: "tool" | "agent";
  span_id: string;
  start: number;
  end: number;
  name: string;
  outcome: string;
}

export type Step = ChatStep | ToolStep;

export interface ParInput {
  cost: number;
  calls: number;
  duration_s: number;
  provisional: boolean;
}

export type Verdict = "on_par" | "over_par" | "far_over_par" | "blind" | "no_par_yet" | "unpriced";

export interface Ledger {
  cost_mid: number;
  cost_actual: number | null;
  provider: number;
  par: number | null;
  over_par: number | null;
  ratio: number | null;
  components: Partial<Record<Component, number>>;
  dominant: Component | "none";
  top_span: string;
  priced_calls: number;
  unpriced_calls: number;
  waste_calls: number;
  duration_over_s: number | null;
}

export interface Issue {
  kind: "blind" | "over_par";
  title: string;
  fingerprint: string[];
  level: "error" | "warning";
}

type PricedChat = ChatStep & { mid: number };

const isPriced = (s: Step): s is PricedChat => s.kind === "chat" && s.mid !== null;

/** Steps in time order; ties broken by end, then span id, so input order never matters. */
export function ordered<T extends Step>(steps: readonly T[]): T[] {
  return [...steps].sort(
    (a, b) =>
      a.start - b.start ||
      a.end - b.end ||
      (a.span_id < b.span_id ? -1 : a.span_id > b.span_id ? 1 : 0),
  );
}

/** What one priced call actually cost: paid when known, else the market mid. */
export function callCost(step: ChatStep): number {
  if (step.mid === null) return 0;
  return step.paid ?? step.mid;
}

/** Chat steps that sit between a failed tool call and the next call to the SAME tool. */
export function wasteCalls(steps: readonly Step[]): ChatStep[] {
  const seq = ordered(steps);
  const waste: ChatStep[] = [];
  seq.forEach((step, i) => {
    if (step.kind !== "chat") return;
    const prev = seq.slice(0, i).reverse().find((s) => s.kind !== "chat");
    const next = seq.slice(i + 1).find((s) => s.kind !== "chat");
    if (
      prev?.kind === "tool" &&
      next?.kind === "tool" &&
      FAILED_OUTCOMES.has(prev.outcome) &&
      next.name === prev.name
    ) {
      waste.push(step);
    }
  });
  return waste;
}

/** Span id of the most expensive call; ties go to the earliest. */
function costliest(steps: readonly ChatStep[]): string {
  let best: ChatStep | undefined;
  for (const s of steps) if (best === undefined || callCost(s) > callCost(best)) best = s;
  return best?.span_id ?? "";
}

/** Largest positive component; on a tie the earlier one in COMPONENTS wins. */
function dominantOf(components: Record<Component, number>, overPar: number): Component | "none" {
  if (overPar <= 0) return "none";
  let best: Component = COMPONENTS[0] ?? "failure";
  for (const c of COMPONENTS) if (components[c] > components[best]) best = c;
  return best;
}

const perCall = (par: ParInput): number => (par.calls ? par.cost / par.calls : par.cost);

export function buildLedger(
  steps: readonly Step[],
  par: ParInput | null,
  broken: boolean,
  durationS: number,
): Ledger {
  const chats = ordered(steps).filter((s): s is ChatStep => s.kind === "chat");
  const priced = chats.filter(isPriced);
  const ledger: Ledger = {
    cost_mid: 0, cost_actual: null, provider: 0, par: null, over_par: null, ratio: null,
    components: {}, dominant: "none", top_span: "", priced_calls: priced.length,
    unpriced_calls: chats.length - priced.length, waste_calls: 0, duration_over_s: null,
  };
  if (!priced.length) return ledger; // nothing is known about cost: no numbers at all

  const market = pySum(priced.map((s) => s.mid));
  const gap = pySum(priced.filter((s) => s.paid !== null).map((s) => (s.paid ?? 0) - s.mid));
  const actual = market + gap;
  ledger.cost_mid = market;
  ledger.cost_actual = actual;
  ledger.provider = gap;
  if (par) {
    ledger.par = par.cost;
    ledger.ratio = par.cost > 0 ? actual / par.cost : null;
    if (par.duration_s > 0) ledger.duration_over_s = durationS - par.duration_s;
  }

  if (broken) {
    const components: Record<Component, number> = {
      failure: actual, waste: 0, detour: 0, bloat: 0, provider: 0,
    };
    ledger.components = components;
    ledger.over_par = actual;
    ledger.dominant = dominantOf(components, actual);
    ledger.top_span = costliest(priced);
    return ledger;
  }
  if (!par) return ledger; // no par yet: marks only

  const wasteIds = new Set(wasteCalls(steps).map((s) => s.span_id));
  const waste = priced.filter((s) => wasteIds.has(s.span_id));
  const productive = priced.filter((s) => !wasteIds.has(s.span_id));
  const w = pySum(waste.map((s) => s.mid));
  const detour = (productive.length - par.calls) * perCall(par);
  const bloat = market - w - par.cost - detour;
  const components: Record<Component, number> = {
    failure: 0,
    waste: pyRound(w, PICO),
    detour: pyRound(detour, PICO),
    bloat: pyRound(bloat, PICO),
    provider: pyRound(gap, PICO),
  };
  const over = actual - par.cost;
  ledger.components = components;
  ledger.over_par = over;
  ledger.waste_calls = waste.length;
  ledger.dominant = dominantOf(components, over);
  ledger.top_span = ledger.dominant === "waste" ? costliest(waste) : costliest(productive);
  return ledger;
}

export function classifyRun(ledger: Ledger, broken: boolean, onParRatio = ON_PAR_RATIO): Verdict {
  if (ledger.priced_calls === 0) return "unpriced";
  if (broken) return "blind";
  if (ledger.par === null || ledger.ratio === null) return "no_par_yet";
  if (ledger.ratio <= onParRatio) return "on_par";
  if (ledger.ratio < FAR_OVER_PAR_RATIO) return "over_par";
  return "far_over_par";
}

export interface IssueRule {
  agent: string;
  task: string;
  blindSpendIssues?: boolean;
  overParIssueRatio?: number;
}

/** The hook's rule (Parline._issues) with the titles of blind_spend_event / over_par_event. */
export function issueFor(
  ledger: Ledger,
  par: ParInput | null,
  broken: boolean,
  rule: IssueRule,
): Issue | null {
  const { agent, task } = rule;
  if (broken) {
    if (!(rule.blindSpendIssues ?? true) || !ledger.priced_calls) return null;
    const actual = ledger.cost_actual ?? ledger.cost_mid;
    return {
      kind: "blind",
      title: `[${agent}/${task}] blind spend: the run failed and ${money(actual)} bought nothing`,
      fingerprint: ["parline", agent, task, "failure"],
      level: "error",
    };
  }
  if (
    par && !par.provisional && ledger.ratio !== null &&
    ledger.ratio >= (rule.overParIssueRatio ?? OVER_PAR_ISSUE_RATIO)
  ) {
    const dominant: Component = ledger.dominant === "none" ? "bloat" : ledger.dominant;
    return {
      kind: "over_par",
      title:
        `[${agent}/${task}] ${ratioText(ledger.ratio)} par: ` +
        `${money(ledger.over_par ?? 0)} over par, ${CAUSE_PHRASES[dominant]}`,
      fingerprint: ["parline", agent, task, dominant],
      level: "warning",
    };
  }
  return null;
}
