/**
 * Links into the user's own Sentry, where Parline's output lives (it adds no UI of its own).
 *
 * sentry.io organizations live on a subdomain (https://<org>.sentry.io/...), the form
 * Sentry's own permalinks use; self-hosted Sentry uses <base>/organizations/<org>/....
 */

export interface SentryTarget {
  org: string;
  /** Empty or "sentry.io" for SaaS; otherwise a self-hosted base URL. */
  host: string;
  environment: string;
  /** Sentry's statsPeriod, e.g. 24h, 14d. */
  period: string;
}

const ORG = /^[a-z0-9][a-z0-9_-]{0,49}$/;
const PERIOD = /^\d{1,3}[mhdw]$/;

export function validOrg(org: string): boolean {
  return ORG.test(org);
}

function base(t: SentryTarget): string | null {
  if (!validOrg(t.org)) return null;
  const host = t.host.trim().replace(/\/+$/, "");
  if (!host || host === "sentry.io" || host === "https://sentry.io") return `https://${t.org}.sentry.io`;
  let url: URL;
  try {
    url = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(host) ? host : `https://${host}`);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return null;
  return `${url.origin}${url.pathname.replace(/\/+$/, "")}/organizations/${t.org}`;
}

function params(t: SentryTarget, query: string): string {
  const p = new URLSearchParams({ query, statsPeriod: PERIOD.test(t.period) ? t.period : "14d" });
  if (t.environment.trim()) p.set("environment", t.environment.trim());
  return p.toString();
}

/** Explore → Traces, agent spans: every run with its parline.* verdict and ledger. */
export function exploreAgentRuns(t: SentryTarget): string | null {
  const b = base(t);
  return b && `${b}/explore/traces/?${params(t, "span.op:gen_ai.invoke_agent")}`;
}

/** Issues raised by Parline: Blind spend, Over par, Spend Regression. */
export function parlineIssues(t: SentryTarget): string | null {
  const b = base(t);
  return b && `${b}/issues/?${params(t, "logger:parline")}`;
}

/** Queries to paste into Explore (README, "What lands in Sentry"). Numeric parline.*
 * attributes must be referenced as tags[<name>,number] (ADR-0001). */
export const EXPLORE_QUERIES = [
  {
    id: "over-par-by-cause",
    title: "Over par by cause",
    query: "span.op:gen_ai.invoke_agent",
    visualize: "sum(tags[parline.over_par.usd,number])",
    groupBy: "parline.dominant",
  },
  {
    id: "efficiency-by-release",
    title: "Efficiency by release",
    query: "span.op:gen_ai.invoke_agent",
    visualize: "avg(tags[parline.efficiency,number])",
    groupBy: "release",
  },
  {
    id: "runs-by-verdict",
    title: "Runs by verdict",
    query: "span.op:gen_ai.invoke_agent",
    visualize: "count()",
    groupBy: "parline.verdict",
  },
] as const;

export function queryText(q: (typeof EXPLORE_QUERIES)[number]): string {
  return `${q.query}\nvisualize: ${q.visualize}\ngroup by: ${q.groupBy}`;
}
