import { describe, expect, it } from "vitest";
import { lanes, logTicks } from "./beeswarm";

describe("lanes", () => {
  it("never puts two dots closer than the gap on one lane", () => {
    const xs = [0, 5, 9, 30, 31, 32, 100];
    const ls = lanes(xs, 12);
    for (let i = 0; i < xs.length; i++)
      for (let j = i + 1; j < xs.length; j++)
        if (ls[i] === ls[j]) expect(Math.abs((xs[i] ?? 0) - (xs[j] ?? 0))).toBeGreaterThanOrEqual(12);
  });
});

describe("logTicks", () => {
  it("gives 1-2-5 ticks inside the range", () => {
    expect(logTicks(0.00009, 0.0011)).toEqual([0.0001, 0.0002, 0.0005, 0.001]);
  });
});
