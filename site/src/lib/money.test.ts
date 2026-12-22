import { describe, expect, it } from "vitest";
import golden from "../data/money_golden.json";
import { money, pct, ratioText } from "./money";
import { decodeNumber, formatFixed, pyRound, pySum } from "./py";

type Pair = [number | string, string];

describe("money / ratio_text / pct equal Python (money_golden.json)", () => {
  it.each(golden.money as Pair[])("money(%s) = %s", (x, expected) => {
    expect(money(decodeNumber(x))).toBe(expected);
  });
  it.each(golden.ratio_text as Pair[])("ratio_text(%s) = %s", (x, expected) => {
    expect(ratioText(decodeNumber(x))).toBe(expected);
  });
  it.each(golden.pct as Pair[])("pct(%s) = %s", (x, expected) => {
    expect(pct(decodeNumber(x))).toBe(expected);
  });
});

describe("Python-exact numerics", () => {
  it("rounds ties to even on the exact binary value, unlike toFixed", () => {
    expect((1.125).toFixed(2)).toBe("1.13"); // why toFixed cannot be used
    expect(formatFixed(1.125, 2)).toBe("1.12");
    expect(formatFixed(0.125, 2)).toBe("0.12");
    expect(formatFixed(2.675, 2)).toBe("2.67"); // 2.675 is 2.67499999… in binary
    expect(formatFixed(1.25, 1)).toBe("1.2");
    expect(formatFixed(1234567.891, 2, { grouping: true })).toBe("1,234,567.89");
    expect(formatFixed(-0.1, 0, { plus: true })).toBe("-0");
    expect(formatFixed(0, 3, { plus: true })).toBe("+0.000");
    expect(formatFixed(5e-324, 3)).toBe("0.000");
  });

  it("round() keeps sign and precision like Python", () => {
    expect(pyRound(0.1 + 0.2, 12)).toBe(0.3);
    expect(Object.is(pyRound(-1e-13, 12), -0)).toBe(true);
    expect(pyRound(0.0010000000000000002, 12)).toBe(0.001);
  });

  it("sum() uses CPython 3.12 compensated summation (values from CPython 3.12.12)", () => {
    expect(pySum([0.1, 0.2, 0.3, 1e16, -1e16])).toBe(0.6); // CPython 3.10 and naive JS: 0
    expect(pySum(Array<number>(10).fill(0.1))).toBe(1.0); // CPython 3.10 and naive JS: 0.9999999999999999
    expect(pySum([1e100, 1.0, -1e100])).toBe(1.0);
    expect(pySum([])).toBe(0);
  });
});
