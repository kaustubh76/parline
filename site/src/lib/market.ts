/**
 * Port of parline.pricing.mark's market maths (spec 6.6), for the host-price explorer.
 *   mid  = median over venues of (tokens_in · p_in + tokens_out · p_out)
 *   best = the cheapest venue for this exact token mix
 * Proven equal to `mark_call` by market.json's marks (see market.test.ts).
 */

export interface Venue {
  provider: string;
  /** USD per input token */
  p_in: number;
  /** USD per output token */
  p_out: number;
  quantization: string;
}

export function venueCost(v: Venue, tokensIn: number, tokensOut: number): number {
  return tokensIn * v.p_in + tokensOut * v.p_out;
}

/** Median; an even count gives the mean of the two middle values. */
export function median(values: readonly number[]): number {
  const s = [...values].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  const upper = s[mid];
  if (upper === undefined) throw new Error("median of an empty list");
  if (s.length % 2) return upper;
  return ((s[mid - 1] ?? upper) + upper) / 2;
}

export interface MarketMark {
  mid: number;
  best: number;
  bestHost: string;
  hosts: number;
}

export function markCall(venues: readonly Venue[], tokensIn: number, tokensOut: number): MarketMark {
  const first = venues[0];
  if (!first) throw new Error("no venues");
  const tin = Math.max(0, Math.trunc(tokensIn));
  const tout = Math.max(0, Math.trunc(tokensOut));
  const costs: number[] = [];
  let best = { cost: Infinity, venue: first };
  for (const v of venues) {
    const cost = venueCost(v, tin, tout);
    costs.push(cost);
    if (cost < best.cost) best = { cost, venue: v }; // first minimum wins, as min() does
  }
  return { mid: median(costs), best: best.cost, bestHost: best.venue.provider, hosts: venues.length };
}
