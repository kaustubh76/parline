/**
 * The onboarding's code generator: Python a user pastes into their agent.
 *
 * Only keys that exist on ParlineConfig are written (config_schema.json is exported from the
 * class itself), only when they differ from the default, and every generated file is proven
 * to run: site/test-fixtures/snippets/*.py are produced from this module (snippet.test.ts)
 * and executed against the real package by tests/unit/test_site_snippets.py.
 */
import { fields } from "../data/config_schema.json";
import type { WriteCostMode } from "./writeCost";

export interface SetupInput {
  /** gen_ai.agent.name: par is learned per agent and task. */
  agent: string;
  /** Sentry release, e.g. my-agent@1.4.0: Spend Regression compares releases. */
  release: string;
  environment: string;
  writeCost: WriteCostMode;
  overParIssueRatio: number;
  blindSpendIssues: boolean;
  /** Tools whose success must back an answer (ParlineConfig.evidence). */
  evidenceTools: string[];
  /** parline.task values: runs of one task should cost about the same. */
  tasks: string[];
}

interface SchemaField {
  name: string;
  default?: unknown;
  choices?: string[];
}
const SCHEMA = fields as SchemaField[];
const FIELD = new Map(SCHEMA.map((f) => [f.name, f]));

function schemaDefault(name: string): unknown {
  const f = FIELD.get(name);
  if (!f) throw new Error(`ParlineConfig has no field ${name}`);
  return f.default;
}

export const DEFAULT_SETUP: SetupInput = {
  agent: "my-agent",
  release: "my-agent@1.0.0",
  environment: "production",
  writeCost: schemaDefault("write_cost") as WriteCostMode,
  overParIssueRatio: schemaDefault("over_par_issue_ratio") as number,
  blindSpendIssues: schemaDefault("blind_spend_issues") as boolean,
  evidenceTools: [],
  tasks: ["default"],
};

export const WRITE_COST_CHOICES = (FIELD.get("write_cost")?.choices ?? []) as WriteCostMode[];

// ------------------------------------------------------------------ Python literals
export function pyStr(s: string): string {
  return JSON.stringify(s); // JSON string escapes are valid Python string escapes
}

export function pyFloat(x: number): string {
  if (!Number.isFinite(x)) throw new Error(`not a finite number: ${x}`);
  return Number.isInteger(x) ? x.toFixed(1) : String(x);
}

function pySet(items: readonly string[]): string {
  return `{${[...new Set(items)].sort().map(pyStr).join(", ")}}`;
}

// ------------------------------------------------------------------ validation
const SLUG = /^[A-Za-z0-9][A-Za-z0-9_.:@/-]*$/;

export type SetupErrors = Partial<Record<keyof SetupInput, string>>;

export function validateSetup(s: SetupInput): SetupErrors {
  const errors: SetupErrors = {};
  if (!s.agent.trim()) errors.agent = "Name the agent: par is learned per agent and task.";
  else if (!SLUG.test(s.agent) || s.agent.length > 64)
    errors.agent = "Use letters, digits and - _ . only (64 at most).";
  if (!s.release.trim()) errors.release = "Set a release: Spend Regression compares releases.";
  else if (/\s/.test(s.release)) errors.release = "A release has no spaces, e.g. my-agent@1.4.0.";
  if (!s.environment.trim() || /\s/.test(s.environment))
    errors.environment = "One word, e.g. production.";
  if (!(s.overParIssueRatio >= 1.25 && s.overParIssueRatio <= 10))
    errors.overParIssueRatio = "Between 1.25 (the on-par line) and 10.";
  if (!s.tasks.length) errors.tasks = "Add at least one task.";
  else if (s.tasks.some((t) => !SLUG.test(t))) errors.tasks = "Task names: letters, digits and - _ . only.";
  if (s.evidenceTools.some((t) => !SLUG.test(t))) errors.evidenceTools = "Tool names as your agent calls them.";
  return errors;
}

// ------------------------------------------------------------------ generation
/** `Parline(...)` keyword arguments that differ from ParlineConfig's defaults. */
export function parlineKwargs(s: SetupInput): [string, string][] {
  const out: [string, string][] = [];
  const add = (name: string, value: string) => {
    if (!FIELD.has(name)) throw new Error(`ParlineConfig has no field ${name}`);
    out.push([name, value]);
  };
  if (s.writeCost !== schemaDefault("write_cost")) add("write_cost", pyStr(s.writeCost));
  if (s.overParIssueRatio !== schemaDefault("over_par_issue_ratio"))
    add("over_par_issue_ratio", pyFloat(s.overParIssueRatio));
  if (s.blindSpendIssues !== schemaDefault("blind_spend_issues"))
    add("blind_spend_issues", s.blindSpendIssues ? "True" : "False");
  if (s.evidenceTools.length) add("evidence", `{${pyStr(s.agent)}: ${pySet(s.evidenceTools)}}`);
  return out;
}

function parlineCall(s: SetupInput): string {
  const kwargs = parlineKwargs(s);
  if (!kwargs.length) return "Parline()";
  return `Parline(\n${kwargs.map(([k, v]) => `    ${k}=${v},`).join("\n")}\n)`;
}

/** Install line(s). No PyPI package exists: install from the repository. */
export function installCommands(repoUrl: string | null): string {
  if (repoUrl) return `pip install "parline @ git+${repoUrl}"`;
  return [
    "# from a checkout of the Parline repository",
    "cd parline",
    "pip install -e .",
  ].join("\n");
}

export function initSnippet(s: SetupInput): string {
  return [
    "import atexit",
    "import os",
    "",
    "import sentry_sdk",
    "from parline import Parline",
    "",
    `parline = ${parlineCall(s)}`,
    "atexit.register(parline.flush)  # keep par, regression state and prices across restarts",
    "",
    "sentry_sdk.init(",
    '    dsn=os.environ["SENTRY_DSN"],',
    `    release=${pyStr(s.release)},`,
    `    environment=${pyStr(s.environment)},`,
    "    traces_sample_rate=1.0,",
    "    before_send_span=parline,",
    ")",
  ].join("\n");
}

export function labelSnippet(s: SetupInput, task: string): string {
  return [
    `with sentry_sdk.start_span(name=${pyStr(`invoke_agent ${s.agent}`)}, attributes={`,
    '        "sentry.op": "gen_ai.invoke_agent",',
    `        "gen_ai.agent.name": ${pyStr(s.agent)},`,
    `        "parline.task": ${pyStr(task)}}):`,
    "    ...  # model calls (gen_ai.chat) and tool calls (gen_ai.execute_tool) run in here",
  ].join("\n");
}

/** For providers that bill per call (OpenRouter returns usage.cost and the serving
 * provider): give Parline the real bill and host on each model-call span. */
export function billingSnippet(): string {
  return [
    "# on each model-call span, once the response is back",
    "if usage_cost is not None:  # OpenRouter: response usage.cost",
    '    span.set_attribute("parline.billed_usd", usage_cost)',
    "if served_by:  # OpenRouter: the response's provider field",
    '    span.set_attribute("parline.served_by", served_by)',
  ].join("\n");
}

/** The downloadable parline_setup.py: init plus one labelled run function. */
export function setupFile(s: SetupInput): string {
  const tasks = s.tasks.length ? s.tasks : ["default"];
  const first = tasks[0] ?? "default";
  return [
    '"""Parline setup, generated by the Parline onboarding.',
    "",
    "Sentry tells you what an agent run cost; Parline adds what it should have cost and",
    "where the rest went. Set SENTRY_DSN, then call run_agent() around each agent run.",
    `Tasks: ${tasks.join(", ")}.`,
    '"""',
    "",
    initSnippet(s),
    "",
    "",
    `def run_agent(question: str, task: str = ${pyStr(first)}) -> None:`,
    '    """One agent run is one gen_ai.invoke_agent span, labelled with its task."""',
    `    with sentry_sdk.start_span(name=${pyStr(`invoke_agent ${s.agent}`)}, attributes={`,
    '            "sentry.op": "gen_ai.invoke_agent",',
    `            "gen_ai.agent.name": ${pyStr(s.agent)},`,
    '            "parline.task": task}):',
    "        ...  # your agent: model calls and tool calls as child spans",
    "",
  ].join("\n");
}
