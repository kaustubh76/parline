/**
 * The onboarding wizard's state: what the user chose, kept in localStorage (versioned) and
 * in the URL hash (which step), so a refresh or a shared link lands in the same place.
 */
import { DEFAULT_SETUP, validateSetup, type SetupErrors, type SetupInput } from "./snippet";
import type { WriteCostMode } from "./writeCost";

export const STEPS = [
  { id: "stack", title: "Your stack", short: "Stack" },
  { id: "install", title: "Install", short: "Install" },
  { id: "init", title: "Initialise", short: "Init" },
  { id: "label", title: "Label your runs", short: "Label" },
  { id: "verify", title: "See it in Sentry", short: "Verify" },
  { id: "done", title: "Done", short: "Done" },
] as const;
export type StepId = (typeof STEPS)[number]["id"];

export type Hosting = "openrouter" | "hosted" | "local";

export interface OnboardState {
  python: "ok" | "old";
  sdk: "3" | "2" | "none";
  hosting: Hosting;
  setup: SetupInput;
  sentry: { org: string; host: string; period: string };
  checks: Record<string, boolean>;
  /** Highest step index reached: steps up to it are clickable in the rail. */
  reached: number;
}

export const STORAGE_KEY = "onboarding";
export const STORAGE_VERSION = 1;

export const DEFAULT_STATE: OnboardState = {
  python: "ok",
  sdk: "3",
  hosting: "openrouter",
  setup: DEFAULT_SETUP,
  sentry: { org: "", host: "", period: "24h" },
  checks: {},
  reached: 0,
};

export const VERIFY_CHECKS = [
  { id: "agent", label: "Agent spans carry parline.verdict and parline.over_par.usd" },
  { id: "tool", label: "Tool spans carry parline.outcome (a 404 reads notfound)" },
  { id: "chat", label: "Model spans carry parline.cost.mid and parline.best_host" },
  { id: "issues", label: "A failed run that spent money opens a Blind spend issue" },
] as const;

export interface Recommendation {
  writeCost: WriteCostMode;
  title: string;
  body: string;
}

/** write_cost advice per hosting (ADR-0004): never invent a bill in Sentry's own fields. */
export function recommend(hosting: Hosting): Recommendation {
  switch (hosting) {
    case "openrouter":
      return {
        writeCost: "billed_only",
        title: "billed_only (the default)",
        body: "OpenRouter returns each call's bill. Hand it to Parline on the model span and it lands in Sentry's own cost fields; nothing is estimated there.",
      };
    case "hosted":
      return {
        writeCost: "billed_only",
        title: "billed_only (the default)",
        body: "Sentry keeps computing its own cost; Parline adds market-priced numbers in parline.* without touching it.",
      };
    case "local":
      return {
        writeCost: "market",
        title: "market",
        body: "Sentry can't price a local model, so its cost panel reads $0. market fills Sentry's cost fields with the market-mid equivalent, labelled parline.cost.basis = market_mid_equivalent.",
      };
  }
}

export function stepIndex(id: string): number {
  return STEPS.findIndex((s) => s.id === id);
}

/** What stops the user leaving a step; empty when they may go on. */
export function blockers(state: OnboardState, step: StepId): SetupErrors {
  const errors = validateSetup(state.setup);
  if (step === "init") {
    // tasks are the next step's business
    return Object.fromEntries(Object.entries(errors).filter(([k]) => k !== "tasks"));
  }
  if (step === "label") return errors.tasks ? { tasks: errors.tasks } : {};
  return {};
}

/** Index of the first step that blocks, or STEPS.length when none does. Nobody may stand
 * on a step past it: the rail, the hash and a pasted link all go through `allowedIndex`. */
export function firstBlocked(state: OnboardState): number {
  const i = STEPS.findIndex((s) => Object.keys(blockers(state, s.id)).length > 0);
  return i === -1 ? STEPS.length : i;
}

export function allowedIndex(state: OnboardState, wanted: number): number {
  return Math.max(0, Math.min(wanted, firstBlocked(state)));
}

// ------------------------------------------------------------------ storage guard
const isStr = (v: unknown): v is string => typeof v === "string";
const isStrList = (v: unknown): v is string[] => Array.isArray(v) && v.length <= 32 && v.every(isStr);

function isSetup(v: unknown): v is SetupInput {
  if (typeof v !== "object" || v === null) return false;
  const s = v as Record<string, unknown>;
  return isStr(s.agent) && isStr(s.release) && isStr(s.environment) &&
    (s.writeCost === "never" || s.writeCost === "billed_only" || s.writeCost === "market") &&
    typeof s.overParIssueRatio === "number" && Number.isFinite(s.overParIssueRatio) &&
    typeof s.blindSpendIssues === "boolean" && isStrList(s.evidenceTools) && isStrList(s.tasks);
}

export function isOnboardState(v: unknown): v is OnboardState {
  if (typeof v !== "object" || v === null) return false;
  const s = v as Record<string, unknown>;
  const sentry = s.sentry as Record<string, unknown> | undefined;
  return (s.python === "ok" || s.python === "old") &&
    (s.sdk === "3" || s.sdk === "2" || s.sdk === "none") &&
    (s.hosting === "openrouter" || s.hosting === "hosted" || s.hosting === "local") &&
    isSetup(s.setup) &&
    typeof sentry === "object" && isStr(sentry.org) && isStr(sentry.host) && isStr(sentry.period) &&
    typeof s.checks === "object" && s.checks !== null &&
    Object.values(s.checks).every((x) => typeof x === "boolean") &&
    typeof s.reached === "number" && Number.isInteger(s.reached) && s.reached >= 0 && s.reached < STEPS.length;
}
