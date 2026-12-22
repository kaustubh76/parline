import { describe, expect, it } from "vitest";
import { decodeState, encodeState, readHashParam } from "./shareState";

const isObj = (v: unknown): v is { a: string } =>
  typeof v === "object" && v !== null && typeof (v as { a?: unknown }).a === "string";

describe("shareState", () => {
  it("round-trips UTF-8 through a URL-safe string", () => {
    const enc = encodeState({ a: "par — ✓ 💸" });
    expect(enc).toMatch(/^[A-Za-z0-9_-]+$/);
    expect(decodeState(enc, isObj)).toEqual({ a: "par — ✓ 💸" });
  });

  it("returns null for anything mangled, oversized or of the wrong shape", () => {
    expect(decodeState("", isObj)).toBeNull();
    expect(decodeState("!!!", isObj)).toBeNull();
    expect(decodeState("a".repeat(9000), isObj)).toBeNull();
    expect(decodeState(encodeState({ b: 1 }), isObj)).toBeNull();
    expect(decodeState(encodeState({ a: "x" }).slice(0, -3), isObj)).toBeNull();
  });

  it("reads a key from the hash", () => {
    expect(readHashParam("#run=abc&x=1", "run")).toBe("abc");
    expect(readHashParam("", "run")).toBeNull();
  });
});
