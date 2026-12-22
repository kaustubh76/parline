import { Check, Minus } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { useMemo, useState } from "react";
import { Card } from "../components/Card";
import { Section } from "../components/Section";
import { Segmented } from "../components/Segmented";
import { SourceBadge } from "../components/SourceBadge";
import { Toggle } from "../components/Toggle";
import { rows as writeCostRows } from "../data/write_cost_table.json";
import { DEMO, heroTrace, type AttrValue, type DemoSpan } from "../lib/data";
import { money } from "../lib/money";
import { spring } from "../lib/motion";
import { isHiddenFailure, shortName } from "../lib/trace";
import { decideWriteCost, WRITE_COST_FIELDS, type PaidBasis, type WriteCostMode } from "../lib/writeCost";
import "./SpanInspector.css";

type Tab = "chat" | "tool" | "agent";

const USD_KEY = /^parline\.(cost\.|c\.|par$|par\.(lo|hi)$|over_par\.usd|provider_gap|conversation\.(spend|blind_spend|over_par))|^gen_ai\.cost\./;

function formatValue(key: string, v: AttrValue): string {
  if (v === null) return "null";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "number") {
    if (USD_KEY.test(key)) return money(v);
    return Number.isInteger(v) ? v.toLocaleString("en-US") : v.toFixed(3);
  }
  return v.length > 90 ? `"${v.slice(0, 89)}…"` : `"${v}"`;
}

const origin = (key: string) => (key.startsWith("parline.") ? "parline" : "sdk");

function pickSpans(): Record<Tab, DemoSpan | undefined> {
  const t = heroTrace();
  const agent = t.spans.find((s) => s.op === "gen_ai.invoke_agent");
  const top = agent?.attributes["parline.top_span"];
  return {
    agent,
    chat: t.spans.find((s) => s.span_id === top) ?? t.spans.find((s) => s.op === "gen_ai.chat"),
    tool: t.spans.find(isHiddenFailure) ?? t.spans.find((s) => s.op === "gen_ai.execute_tool"),
  };
}

function AttributeTable({ span, onlyParline }: { span: DemoSpan; onlyParline: boolean }) {
  const entries = Object.entries(span.attributes)
    .filter(([k]) => !onlyParline || k.startsWith("parline."))
    .sort(([a], [b]) => Number(b.startsWith("parline.")) - Number(a.startsWith("parline.")) || a.localeCompare(b)); // Parline's first: they are the point
  return (
    <table className="si-table">
      <caption className="sr-only">Attributes of {shortName(span)}</caption>
      <thead><tr><th scope="col">attribute</th><th scope="col">value</th><th scope="col">written by</th></tr></thead>
      <tbody>
        <AnimatePresence initial={false}>
          {entries.map(([k, v], i) => (
            <m.tr key={k} className={`si-row si-row--${origin(k)}`} layout="position"
              initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0, transition: { ...spring.snappy, delay: Math.min(i * 0.012, 0.25) } }} exit={{ opacity: 0 }}>
              <td className="mono si-key">{k}</td>
              <td className="mono si-val" title={String(v)}>{formatValue(k, v)}</td>
              <td><span className={`si-origin si-origin--${origin(k)}`}>{origin(k) === "parline" ? "Parline" : "SDK / agent"}</span></td>
            </m.tr>
          ))}
        </AnimatePresence>
      </tbody>
    </table>
  );
}

function WriteCostExplorer() {
  const [mode, setMode] = useState<WriteCostMode>("billed_only");
  const [billed, setBilled] = useState(false);
  const [hostKnown, setHostKnown] = useState(true);
  const [sentryPrices, setSentryPrices] = useState(false);
  const [existing, setExisting] = useState(false);
  const paidBasis: PaidBasis = billed ? "billed" : hostKnown ? "host_price" : "none";
  const d = decideWriteCost({ mode, existingCost: existing, paidBasis, sentryPricesModel: sentryPrices });
  const row = writeCostRows.find((r) => r.mode === mode && r.existing_cost === existing && r.paid_basis === paidBasis && r.sentry_prices_model === sentryPrices);

  return (
    <div className="si-wc">
      <div className="si-wc__head">
        <h3 className="si-h">Sentry's own cost fields</h3>
        <p className="muted">Parline's numbers always go in <code>parline.*</code>. Whether it also fills Sentry's <code>gen_ai.cost.*</code> is your choice (ADR-0004):</p>
      </div>
      <Segmented label="write_cost" value={mode} onChange={setMode}
        options={[{ value: "never", label: "never" }, { value: "billed_only", label: "billed_only (default)" }, { value: "market", label: "market" }]} />
      <div className="si-wc__toggles">
        <Toggle checked={billed} onChange={setBilled} label="Provider returned a bill" description="e.g. OpenRouter's usage.cost on the response" />
        <Toggle checked={hostKnown} onChange={setHostKnown} disabled={billed} label="Serving host is known" description="its list price for these tokens" />
        <Toggle checked={sentryPrices} onChange={setSentryPrices} label="Sentry prices this model itself" description="the span's model name is an exact catalog id" />
        <Toggle checked={existing} onChange={setExisting} label="A cost is already on the span" description="set by the app or an integration" />
      </div>
      <m.div className="si-wc__result" key={`${mode}${paidBasis}${String(sentryPrices)}${String(existing)}`} initial={{ opacity: 0.4, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={spring.snappy}>
        <ul className="si-fields">
          {WRITE_COST_FIELDS.map((f) => (
            <li key={f} className={d.writes ? "is-on" : ""}>
              <span className="si-fields__icon" aria-hidden="true">{d.writes ? <Check size={14} /> : <Minus size={14} />}</span>
              <code>{f}</code>
              <span className="sr-only">{d.writes ? "written" : "not written"}</span>
              {d.writes && f === "parline.cost.basis" && <span className="si-basis">{d.basis}</span>}
              {d.writes && f === "gen_ai.cost.total_tokens" && row?.total != null && <span className="si-basis tabular">{money(row.total)}</span>}
            </li>
          ))}
        </ul>
        <p className="si-reason">{d.reason}</p>
      </m.div>
    </div>
  );
}

export function SpanInspector() {
  const spans = useMemo(() => pickSpans(), []);
  const [tab, setTab] = useState<Tab>("tool");
  const [onlyParline, setOnlyParline] = useState(false);
  const span = spans[tab];
  return (
    <Section
      id="inspector"
      eyebrow="What lands in Sentry"
      title={<>Attributes, not a new UI.</>}
      lede={<>Parline writes onto the spans Sentry already stores, in one update at the end of the hook, so Explore, dashboards and alerts can use them. Numeric ones are queried in the typed form, e.g. <code>sum(tags[parline.over_par.usd,number])</code>.</>}
      aside={<SourceBadge source={DEMO.trace_set.source} />}
      tone="mint"
      edge="wave"
    >
      <div className="si">
        <Card className="si-main screen" spotlight={false}>
          <div className="si-main__bar">
            <Segmented label="Which span" value={tab} onChange={setTab}
              options={[{ value: "tool", label: "Tool call" }, { value: "chat", label: "Model call" }, { value: "agent", label: "Agent run" }]} />
            <Toggle checked={onlyParline} onChange={setOnlyParline} label="Only what Parline adds" />
          </div>
          {span && (
            <>
              <p className="si-span mono">
                <span className="muted">{span.op}</span> · {shortName(span)} · status <strong>{span.status}</strong>
                {isHiddenFailure(span) && <span className="si-hidden"> GitHub said 404; the span says ok</span>}
              </p>
              <div className="si-scroll"><AttributeTable span={span} onlyParline={onlyParline} /></div>
            </>
          )}
        </Card>
        <Card className="si-side" spotlight={false}>
          <WriteCostExplorer />
        </Card>
      </div>
    </Section>
  );
}
