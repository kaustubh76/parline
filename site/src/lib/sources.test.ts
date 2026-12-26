import { describe, expect, it } from "vitest";
import demo from "../data/demo.json";
import field from "../data/runs_field.json";
import { MEASURED, notReal, scriptedDataProblem } from "./sources";

const real = (environment = "challenge") => ({ environment, kind: "real", label: "collection · real runs", runs: 120 });
const scripted = { environment: "offline", kind: "synthetic", label: "scripted demo · synthetic numbers" };

describe("what a production build may ship", () => {
  it("passes when the hero and every demo part are real", () => {
    expect(scriptedDataProblem({
      "runs_field.json": { source: real(), runs: [] },
      "demo.json": { trace_set: { source: real() }, statement_set: { source: real() } },
    })).toBeNull();
  });

  it("names every dataset that is not real, part by part", () => {
    const problem = scriptedDataProblem({
      "runs_field.json": { source: { environment: "synthetic", kind: "synthetic", label: "x" } },
      "demo.json": { trace_set: { source: scripted }, statement_set: { source: real() } },
    });
    expect(problem).toContain("runs_field.json: synthetic");
    expect(problem).toContain('demo.json (trace_set): synthetic, environment "offline"');
    expect(problem).not.toContain("statement_set");
    expect(problem).toContain("make site-data REAL=out");
  });

  it("refuses unlabelled or missing data rather than trusting it", () => {
    expect(notReal("demo.json", { trace_set: { traces: [] } })).toEqual([
      { file: "demo.json", part: "", kind: "unlabelled", environment: "" },
    ]);
    expect(notReal("runs_field.json", undefined)[0]?.kind).toBe("unreadable");
    expect(scriptedDataProblem({})).toContain("runs_field.json: unreadable");
  });

  it("checks exactly the files the site presents as runs", () => {
    expect([...MEASURED]).toEqual(["runs_field.json", "demo.json"]);
  });

  it("agrees with the shipped files' own labels", () => {
    const shipped = { "runs_field.json": field, "demo.json": demo };
    const allReal = field.source.kind === "real"
      && demo.trace_set.source.kind === "real" && demo.statement_set.source.kind === "real";
    expect(scriptedDataProblem(shipped) === null).toBe(allReal);
  });
});
