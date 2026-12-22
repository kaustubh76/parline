import { Bot } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { CopyButton } from "../components/CopyButton";
import { spring } from "../lib/motion";
import type { Hosting, OnboardState } from "../lib/onboarding";
import { decideWriteCost, WRITE_COST_FIELDS, type PaidBasis } from "../lib/writeCost";
import "./SpanPreview.css";

/*
 * Your span in Sentry, live. Every choice in the wizard re-renders the agent span the way
 * Parline would leave it: the names you set, what Parline computes per run, which of
 * Sentry's own cost fields get written (the same write_cost truth table as the landing
 * page's inspector), and when an issue would open. Changed values flash.
 */

/** What each hosting choice implies for the write_cost decision (see recommend()). */
const ASSUME: Record<Hosting, { paidBasis: PaidBasis; sentryPricesModel: boolean; note: string }> = {
  openrouter: { paidBasis: "billed", sentryPricesModel: false, note: "OpenRouter returns each call's bill" },
  hosted: { paidBasis: "none", sentryPricesModel: true, note: "Sentry prices this provider's models itself" },
  local: { paidBasis: "none", sentryPricesModel: false, note: "no bill, and Sentry can't price a local model" },
};

function Row({ k, v, kind }: { k: string; v: string; kind: "set" | "computed" | "on" | "off" }) {
  return (
    <m.li layout transition={spring.snappy} className={`sp-row sp-row--${kind}`}>
      <code className="sp-row__k">{k}</code>
      <span key={v} className="sp-row__v">{v}</span>
    </m.li>
  );
}

export function SpanPreview({ state }: { state: OnboardState }) {
  const s = state.setup;
  const task = s.tasks[0] ?? "default";
  const a = ASSUME[state.hosting];
  const d = decideWriteCost({ mode: s.writeCost, existingCost: false, paidBasis: a.paidBasis, sentryPricesModel: a.sentryPricesModel });
  const query = `span.op:gen_ai.invoke_agent parline.task:${task}`;
  return (
    <aside className="sp" aria-label="Your agent span in Sentry, as configured so far">
      <div className="sp__head">
        <span className="sp__live" aria-hidden="true" />
        <span>Your span in Sentry</span>
        <span className="sp__tag">live</span>
      </div>
      <div className="sp__card screen">
        <p className="sp__name mono">
          <Bot size={14} aria-hidden="true" /> invoke_agent {s.agent || "…"}
        </p>
        <p className="sp__meta mono">release {s.release || "…"} · env {s.environment || "…"}</p>
        <ul className="sp__rows">
          <Row k="gen_ai.agent.name" v={s.agent || "…"} kind="set" />
          <Row k="parline.task" v={s.tasks.length > 1 ? `${task} (+${s.tasks.length - 1} more)` : task} kind="set" />
          <Row k="parline.verdict" v="per run: on_par … blind" kind="computed" />
          <Row k="parline.par" v="median of your clean runs" kind="computed" />
          <Row k="parline.over_par.usd" v="actual − par, in 5 causes" kind="computed" />
          {WRITE_COST_FIELDS.map((f) => (
            <Row key={f} k={f} kind={d.writes ? "on" : "off"}
              v={d.writes ? (f === "parline.cost.basis" ? d.basis ?? "written" : "written") : "not written"} />
          ))}
        </ul>
        <p className="sp__why">
          <strong>write_cost={s.writeCost}</strong>: {d.reason}
        </p>
        <p className="sp__assume">assuming {a.note}</p>
      </div>
      <ul className="sp__issues" aria-label="When Parline opens an issue">
        <li><span className="sp__lvl sp__lvl--warn">warning</span> Over par at ≥ {s.overParIssueRatio.toFixed(2)}× a firm par</li>
        <AnimatePresence initial={false}>
          {s.blindSpendIssues && (
            <m.li key="blind" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
              <span className="sp__lvl sp__lvl--err">error</span> Blind spend: a broken run that cost money
            </m.li>
          )}
        </AnimatePresence>
        {s.evidenceTools.length > 0 && (
          <li><span className="sp__lvl">path</span> answers backed by {s.evidenceTools.join(", ")}</li>
        )}
      </ul>
      <div className="sp__query">
        <code>{query}</code>
        <CopyButton text={query} label="Explore query" />
      </div>
    </aside>
  );
}
