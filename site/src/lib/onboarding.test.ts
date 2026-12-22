import { describe, expect, it } from "vitest";
import { blockers, DEFAULT_STATE, isOnboardState, recommend, stepIndex, STEPS } from "./onboarding";
import { WRITE_COST_CHOICES } from "./snippet";

describe("onboarding model", () => {
  it("defaults are a valid state and block nothing", () => {
    expect(isOnboardState(DEFAULT_STATE)).toBe(true);
    for (const s of STEPS) expect(blockers(DEFAULT_STATE, s.id)).toEqual({});
  });

  it("recommends only real write_cost values; market only for local models", () => {
    for (const h of ["openrouter", "hosted", "local"] as const) expect(WRITE_COST_CHOICES).toContain(recommend(h).writeCost);
    expect(recommend("local").writeCost).toBe("market");
    expect(recommend("openrouter").writeCost).toBe("billed_only");
  });

  it("each step blocks only on its own fields", () => {
    const bad = { ...DEFAULT_STATE, setup: { ...DEFAULT_STATE.setup, agent: "", tasks: [] } };
    expect(Object.keys(blockers(bad, "init"))).toEqual(["agent"]);
    expect(Object.keys(blockers(bad, "label"))).toEqual(["tasks"]);
    expect(blockers(bad, "stack")).toEqual({});
  });

  it("refuses stored state of another shape", () => {
    expect(isOnboardState({ ...DEFAULT_STATE, reached: 99 })).toBe(false);
    expect(isOnboardState({ ...DEFAULT_STATE, setup: { ...DEFAULT_STATE.setup, writeCost: "always" } })).toBe(false);
    expect(isOnboardState(null)).toBe(false);
  });

  it("maps step ids to positions", () => {
    expect(stepIndex("init")).toBe(2);
    expect(stepIndex("nope")).toBe(-1);
  });
});
