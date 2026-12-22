import { describe, expect, it } from "vitest";
import { EXPLORE_QUERIES, exploreAgentRuns, parlineIssues, queryText, validOrg } from "./sentryLinks";

const target = { org: "acme", host: "", environment: "production", period: "14d" };

describe("links into Sentry", () => {
  it("uses the org subdomain on sentry.io, as Sentry's permalinks do", () => {
    expect(exploreAgentRuns(target)).toBe(
      "https://acme.sentry.io/explore/traces/?query=span.op%3Agen_ai.invoke_agent&statsPeriod=14d&environment=production",
    );
    expect(parlineIssues(target)).toBe(
      "https://acme.sentry.io/issues/?query=logger%3Aparline&statsPeriod=14d&environment=production",
    );
  });

  it("uses /organizations/<org>/ on self-hosted Sentry", () => {
    expect(parlineIssues({ ...target, host: "https://sentry.example.com/" })).toBe(
      "https://sentry.example.com/organizations/acme/issues/?query=logger%3Aparline&statsPeriod=14d&environment=production",
    );
  });

  it("refuses what is not a Sentry location", () => {
    expect(exploreAgentRuns({ ...target, org: "Not An Org" })).toBeNull();
    expect(exploreAgentRuns({ ...target, host: "javascript:alert(1)" })).toBeNull();
    expect(exploreAgentRuns({ ...target, host: "not a url" })).toBeNull();
    expect(validOrg("acr-rm")).toBe(true);
  });

  it("drops an empty environment and falls back to 14d for a bad period", () => {
    expect(exploreAgentRuns({ ...target, environment: " ", period: "forever" })).toBe(
      "https://acme.sentry.io/explore/traces/?query=span.op%3Agen_ai.invoke_agent&statsPeriod=14d",
    );
  });

  it("queries reference numeric attributes in the typed form", () => {
    for (const q of EXPLORE_QUERIES) {
      expect(q.visualize === "count()" || /tags\[parline\.[a-z_.]+,number\]/.test(q.visualize)).toBe(true);
      expect(queryText(q)).toContain(q.groupBy);
    }
  });
});
