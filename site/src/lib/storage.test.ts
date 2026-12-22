import { describe, expect, it, vi } from "vitest";
import { clearState, loadState, saveState } from "./storage";

const isNums = (v: unknown): v is number[] => Array.isArray(v) && v.every((x) => typeof x === "number");

describe("storage", () => {
  it("round-trips a value of the same version", () => {
    expect(saveState("k", 1, [1, 2])).toBe(true);
    expect(loadState("k", 1, isNums)).toEqual([1, 2]);
  });

  it("ignores another version, a failed guard and corrupt JSON", () => {
    saveState("k", 1, [1]);
    expect(loadState("k", 2, isNums)).toBeNull();
    saveState("k", 1, ["x"]);
    expect(loadState("k", 1, isNums)).toBeNull();
    localStorage.setItem("parline:k", "{not json");
    expect(loadState("k", 1, isNums)).toBeNull();
  });

  it("never throws when storage does", () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(saveState("k", 1, [1])).toBe(false);
    spy.mockRestore();
    clearState("k");
    expect(loadState("k", 1, isNums)).toBeNull();
  });
});
