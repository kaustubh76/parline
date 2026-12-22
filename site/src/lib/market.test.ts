import { describe, expect, it } from "vitest";
import raw from "../data/market.json";
import { markCall, median, type Venue } from "./market";

interface Model {
  id: string; venues: Venue[];
  marks: { tokens_in: number; tokens_out: number; mid: number; best: number; best_host: string; hosts: number }[];
}
const market = raw as unknown as { models: Model[] };

describe("markCall equals parline.pricing.mark.mark_call (market.json)", () => {
  const cases = market.models.flatMap((m) => m.marks.map((k) => [`${m.id} ${k.tokens_in}/${k.tokens_out}`, m, k] as const));
  it.each(cases)("%s", (_label, model, k) => {
    const got = markCall(model.venues, k.tokens_in, k.tokens_out);
    expect(got.mid).toBeCloseTo(k.mid, 15);
    expect(got.best).toBeCloseTo(k.best, 15);
    expect(got.bestHost).toBe(k.best_host);
    expect(got.hosts).toBe(k.hosts);
  });

  it("median of an even count is the mean of the middle two", () => {
    expect(median([4, 1, 3, 2])).toBe(2.5);
    expect(() => median([])).toThrow();
  });
});
