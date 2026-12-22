/**
 * Python-exact numerics, so the site's TypeScript ports give the same numbers as Parline.
 *
 * - `pySum`: CPython ≥ 3.12 `sum()` over floats (Neumaier compensated summation).
 * - `formatFixed`: Python's `f"{x:.Nf}"` (round half to even on the exact binary value),
 *   with the `+` and `,` options. JavaScript's `toFixed` rounds ties up instead
 *   (`(1.125).toFixed(2)` is "1.13", Python gives "1.12"), so it cannot be used.
 * - `pyRound`: Python's `round(x, n)` for floats: the double nearest the correctly rounded
 *   decimal, which is what `formatFixed` produces, parsed back.
 */

/** CPython 3.12+ `sum(iterable_of_floats)`: Neumaier summation, compensation added last. */
export function pySum(values: Iterable<number>): number {
  let total = 0;
  let c = 0;
  for (const x of values) {
    const t = total + x;
    if (Math.abs(total) >= Math.abs(x)) c += total - t + x;
    else c += x - t + total;
    total = t;
  }
  // CPython: "don't let adding the compensation convert an infinite sum to a NaN".
  if (c !== 0 && Number.isFinite(c)) total += c;
  return total;
}

const VIEW = new DataView(new ArrayBuffer(8));

/** x = mantissa · 2^exponent exactly (x finite, sign dropped). */
function decompose(x: number): { mantissa: bigint; exponent: number } {
  VIEW.setFloat64(0, x);
  const hi = VIEW.getUint32(0);
  const lo = VIEW.getUint32(4);
  const biased = (hi >>> 20) & 0x7ff;
  const fraction = (BigInt(hi & 0xfffff) << 32n) | BigInt(lo);
  if (biased === 0) return { mantissa: fraction, exponent: -1074 };
  return { mantissa: fraction | (1n << 52n), exponent: biased - 1075 };
}

/** round_half_even(|x| · 10^digits) as an exact integer. */
function scaledHalfEven(x: number, digits: number): bigint {
  const { mantissa, exponent } = decompose(x);
  const scale = 10n ** BigInt(digits);
  if (exponent >= 0) return mantissa * (1n << BigInt(exponent)) * scale;
  const num = mantissa * scale;
  const den = 1n << BigInt(-exponent);
  const q = num / den;
  const twice = (num % den) * 2n;
  if (twice > den || (twice === den && q % 2n === 1n)) return q + 1n;
  return q;
}

function group(intPart: string): string {
  return intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

export interface FormatOptions {
  /** Python's `+` flag: always show the sign. */
  plus?: boolean;
  /** Python's `,` flag: thousands separators in the integer part. */
  grouping?: boolean;
}

/** Python's `format(x, f"{'+' if plus}{',' if grouping}.{digits}f")`. */
export function formatFixed(x: number, digits: number, options: FormatOptions = {}): string {
  const negative = x < 0 || Object.is(x, -0);
  const sign = negative ? "-" : options.plus ? "+" : "";
  if (Number.isNaN(x)) return `${options.plus ? "+" : ""}nan`;
  if (!Number.isFinite(x)) return `${sign}inf`;
  const n = x === 0 ? 0n : scaledHalfEven(Math.abs(x), digits);
  const text = n.toString().padStart(digits + 1, "0");
  let intPart = digits ? text.slice(0, -digits) : text;
  const fracPart = digits ? text.slice(-digits) : "";
  if (options.grouping) intPart = group(intPart);
  return `${sign}${intPart}${digits ? `.${fracPart}` : ""}`;
}

/** Python's `round(x, digits)` for a float. */
export function pyRound(x: number, digits: number): number {
  if (!Number.isFinite(x)) return x;
  return Number(formatFixed(x, digits));
}

/** Decode the names site_data.py writes for values JSON cannot hold. */
export function decodeNumber(value: number | string): number {
  if (typeof value === "number") return value;
  if (value === "Infinity") return Infinity;
  if (value === "-Infinity") return -Infinity;
  if (value === "NaN") return NaN;
  throw new Error(`not a number: ${value}`);
}
