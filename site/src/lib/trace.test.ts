import { describe, expect, it } from "vitest";
import { DEMO, heroTrace } from "./data";
import { isHiddenFailure, ledgerParts, shortName, spanKind, traceRows } from "./trace";

describe("traceRows", () => {
  it("puts the agent first, nests children, and has the agent arrive last", () => {
    const rows = traceRows(heroTrace());
    expect(rows[0]?.span.op).toBe("gen_ai.invoke_agent");
    expect(rows[0]?.depth).toBe(0);
    expect(rows[0]?.arrival).toBe(rows.length - 1); // ends last: streamed last
    expect(rows.filter((r) => spanKind(r.span.op) === "http").every((r) => r.depth === 2)).toBe(true);
    expect(new Set(rows.map((r) => r.arrival)).size).toBe(rows.length);
  });

  it("covers every span of every demo trace exactly once", () => {
    for (const t of DEMO.trace_set.traces) expect(traceRows(t).length).toBe(t.spans.length);
  });
});

describe("hero facts the page states", () => {
  it("has tool calls Sentry records as ok that Parline marks failed", () => {
    expect(heroTrace().spans.filter(isHiddenFailure).length).toBeGreaterThan(0);
  });

  it("splits over par into parts that add up to actual − par", () => {
    const agent = heroTrace().spans.find((s) => s.op === "gen_ai.invoke_agent");
    const l = agent ? ledgerParts(agent) : null;
    expect(l).not.toBeNull();
    if (!l) return;
    const sum = l.parts.reduce((s, p) => s + p.usd, 0);
    expect(sum).toBeCloseTo(l.actual - l.par, 12);
  });

  it("shortens names for display", () => {
    expect(shortName({ name: "chat qwen/qwen3.8-27b" } as never)).toBe("chat qwen3.8-27b");
    expect(shortName({ name: "GET https://api.github.com/search/repositories" } as never)).toBe("GET /search/repositories");
  });
});
