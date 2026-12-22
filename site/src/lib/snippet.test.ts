import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  billingSnippet, DEFAULT_SETUP, initSnippet, installCommands, labelSnippet, parlineKwargs, pyFloat, pyStr,
  setupFile, validateSetup, WRITE_COST_CHOICES, type SetupInput,
} from "./snippet";

/**
 * Example setups. Each one is written to site/test-fixtures/snippets/<name>.py and run against
 * the real package by tests/unit/test_site_snippets.py, which also checks the resulting
 * ParlineConfig against expected.json. Run `UPDATE_SNIPPETS=1 npx vitest run snippet` after
 * changing the generator.
 */
const EXAMPLES: Record<string, SetupInput> = {
  defaults: DEFAULT_SETUP,
  market_local: {
    ...DEFAULT_SETUP, agent: "repo-scout", release: "repo-scout@1.4.0", writeCost: "market",
    overParIssueRatio: 3, evidenceTools: ["search_issues", "get_latest_release"],
    tasks: ["release_lookup", "issue_search"],
  },
  quiet: {
    ...DEFAULT_SETUP, agent: "support.bot", release: "support-bot@2.0.0-rc.1", environment: "staging",
    writeCost: "never", overParIssueRatio: 1.5, blindSpendIssues: false, tasks: ["triage", "refund.lookup"],
  },
};

const DIR = join(import.meta.dirname, "..", "..", "test-fixtures", "snippets");
const UPDATE = process.env.UPDATE_SNIPPETS === "1";

function expectedConfig(s: SetupInput) {
  return {
    write_cost: s.writeCost,
    over_par_issue_ratio: s.overParIssueRatio,
    blind_spend_issues: s.blindSpendIssues,
    evidence: s.evidenceTools.length ? { [s.agent]: [...s.evidenceTools].sort() } : {},
    release: s.release,
    environment: s.environment,
    agent: s.agent,
    tasks: s.tasks,
    label: labelSnippet(s, s.tasks[0] ?? "default"),
    billing: billingSnippet(),
  };
}

describe("generated Python", () => {
  it.each(Object.entries(EXAMPLES))("fixture %s is up to date", (name, input) => {
    expect(validateSetup(input)).toEqual({});
    const path = join(DIR, `${name}.py`);
    const text = setupFile(input);
    if (UPDATE) {
      mkdirSync(DIR, { recursive: true });
      writeFileSync(path, text);
    }
    expect(readFileSync(path, "utf-8"), "run UPDATE_SNIPPETS=1 npx vitest run snippet").toBe(text);
  });

  it("expected.json is up to date", () => {
    const path = join(DIR, "expected.json");
    const text = `${JSON.stringify(Object.fromEntries(Object.entries(EXAMPLES).map(([k, v]) => [k, expectedConfig(v)])), null, 1)}\n`;
    if (UPDATE) writeFileSync(path, text);
    expect(readFileSync(path, "utf-8")).toBe(text);
  });

  it("writes only non-default keys, so the default setup is the README's one line", () => {
    expect(parlineKwargs(DEFAULT_SETUP)).toEqual([]);
    expect(initSnippet(DEFAULT_SETUP)).toContain("parline = Parline()\n");
    expect(initSnippet(DEFAULT_SETUP)).toContain("before_send_span=parline,");
  });

  it("writes the evidence set sorted and de-duplicated, keyed by agent", () => {
    const kw = parlineKwargs({ ...DEFAULT_SETUP, agent: "a", evidenceTools: ["z", "b", "z"] });
    expect(kw).toEqual([["evidence", '{"a": {"b", "z"}}']]);
  });

  it("offers exactly ParlineConfig's write_cost choices", () => {
    expect(WRITE_COST_CHOICES).toEqual(["never", "billed_only", "market"]);
  });

  it("labels a run with its task", () => {
    const text = labelSnippet(DEFAULT_SETUP, "release_lookup");
    expect(text).toContain('"parline.task": "release_lookup"}):');
    expect(text).toContain('"sentry.op": "gen_ai.invoke_agent"');
  });

  it("never claims a PyPI package", () => {
    expect(installCommands(null)).not.toMatch(/pip install parline\b/);
    expect(installCommands("https://github.com/x/parline")).toBe('pip install "parline @ git+https://github.com/x/parline"');
  });

  it("escapes strings and writes Python floats", () => {
    expect(pyStr('a"b\\c\n')).toBe('"a\\"b\\\\c\\n"');
    expect(pyFloat(2)).toBe("2.0");
    expect(pyFloat(1.25)).toBe("1.25");
    expect(() => pyFloat(Infinity)).toThrow();
  });
});

describe("validateSetup", () => {
  it("names each bad field", () => {
    const errors = validateSetup({
      ...DEFAULT_SETUP, agent: " ", release: "my agent 1", environment: "", overParIssueRatio: 1.1,
      tasks: [], evidenceTools: ["bad name"],
    });
    expect(Object.keys(errors).sort()).toEqual(
      ["agent", "environment", "evidenceTools", "overParIssueRatio", "release", "tasks"],
    );
  });
});
