import { Sparkles } from "lucide-react";
import { describe, expect, it } from "vitest";
import { grouped, rank, type Command } from "./commands";

const cmd = (id: string, label: string, group = "Go to", keywords: string[] = []): Command => ({
  id, label, group, keywords, icon: Sparkles, run: () => undefined,
});

const ALL = [
  cmd("pg", "Ledger playground"),
  cmd("ci", "Run the CI gate", "Do", ["statement", "fail-above"]),
  cmd("retry", "Load “Retry storm”", "Playground"),
  cmd("theme", "Switch to light theme", "Settings", ["dark", "mode"]),
  cmd("market", "Market marks"),
];

describe("command ranking", () => {
  it("keeps every command, in order, for an empty query", () => {
    expect(rank(ALL, "  ").map((r) => r.command.id)).toEqual(["pg", "ci", "retry", "theme", "market"]);
  });

  it("prefers a prefix, then a word start, then a substring, then keywords, then a subsequence", () => {
    const ids = (q: string) => rank(ALL, q).map((r) => r.command.id);
    expect(ids("mar")[0]).toBe("market"); // prefix
    expect(ids("gate")).toEqual(["ci"]); // word start
    expect(ids("stor")).toEqual(["retry"]); // word start inside the quotes
    expect(ids("fail")).toEqual(["ci"]); // keyword only
    expect(ids("lgp")).toEqual(["pg"]); // l-edger p-lay-g-round: subsequence... in order
    expect(ids("zzz")).toEqual([]);
  });

  it("reports which letters matched, by index in the label", () => {
    const [r] = rank(ALL, "gate");
    expect(r?.hits).toEqual([11, 12, 13, 14]);
    expect("Run the CI gate".slice(11, 15)).toBe("gate");
    expect(rank(ALL, "fail")[0]?.hits).toEqual([]); // a keyword match highlights nothing in the label
  });

  it("groups keep the order they first appear in", () => {
    expect(grouped(rank(ALL, "")).map((g) => g.group)).toEqual(["Go to", "Do", "Playground", "Settings"]);
  });

  it("breaks a tie for the label where the match comes earlier, so 'ci gate' runs the gate", () => {
    const list = [
      cmd("go-statement", "Release statement and CI gate", "Go to", ["ci", "statement"]), // listed first
      cmd("run-ci", "Run the CI gate", "Do", ["statement", "pipeline"]),
    ];
    const ids = (q: string) => rank(list, q).map((r) => r.command.id);
    expect(ids("ci gate")).toEqual(["run-ci", "go-statement"]); // both word starts: index 8 beats 22
    expect(ids("gate")).toEqual(["run-ci", "go-statement"]);
    expect(ids("ci")).toEqual(["run-ci", "go-statement"]);
    expect(ids("statement")).toEqual(["go-statement", "run-ci"]); // a word start still beats a keyword
    expect(rank(list, "ci gate")[1]?.hits).toEqual([22, 23, 24, 25, 26, 27, 28]); // hits are unchanged
  });

  it("keeps the list order when the matches start at the same place", () => {
    const list = [cmd("b", "Load “Retry storm”", "Playground"), cmd("a", "Load “Clean run”", "Playground")];
    expect(rank(list, "load").map((r) => r.command.id)).toEqual(["b", "a"]);
  });
});
