import { ArrowRight, Sparkles } from "lucide-react";
import { m } from "motion/react";
import { Band } from "../components/Band";
import { Button } from "../components/Button";
import { CopyButton } from "../components/CopyButton";
import { Sticker } from "../components/Sticker";
import { START_URL } from "../config";
import { heroTrace, type AttrValue, type DemoTrace } from "../lib/data";
import { money } from "../lib/money";
import { fadeUp, spring, stagger } from "../lib/motion";
import { DotField } from "../motion/DotField";
import { Marquee } from "../motion/Marquee";
import { ParField } from "./hero/ParField";
import "./Hero.css";

const ONE_LINE = "before_send_span=Parline()";

const AGENT_KEYS = [
  "parline.verdict", "parline.ratio", "parline.over_par.usd", "parline.efficiency", "parline.path.verdict",
  "parline.hidden_tool_failures", "parline.failed_tool_calls",
];

function fmt(key: string, v: AttrValue): string {
  if (typeof v === "number") {
    if (key.endsWith(".usd") || key.includes(".cost")) return money(v);
    return Number.isInteger(v) ? String(v) : v.toFixed(2);
  }
  return String(v);
}

/** Real attribute values off the hero trace (demo.json): what Parline wrote on those spans. */
export function tickerItems(trace: DemoTrace): [string, string][] {
  const agent = trace.spans.find((s) => s.op === "gen_ai.invoke_agent");
  const tool = trace.spans.find((s) => s.attributes["parline.outcome"] === "notfound")
    ?? trace.spans.find((s) => "parline.outcome" in s.attributes);
  const chat = trace.spans.find((s) => "parline.best_host" in s.attributes);
  const items: [string, string][] = [];
  for (const k of AGENT_KEYS) {
    const v = agent?.attributes[k];
    if (v !== undefined && v !== null) items.push([k, fmt(k, v)]);
  }
  const outcome = tool?.attributes["parline.outcome"];
  if (outcome !== undefined && outcome !== null) items.push(["parline.outcome", fmt("parline.outcome", outcome)]);
  for (const k of ["parline.cost.mid", "parline.best_host"]) {
    const v = chat?.attributes[k];
    if (v !== undefined && v !== null) items.push([k, fmt(k, v)]);
  }
  return items;
}

const TICKER = tickerItems(heroTrace());

export function Hero() {
  return (
    <>
      <section className="hero band band--ink" id="top" aria-labelledby="hero-title">
        <DotField />
        <div className="container hero__grid">
          <m.div className="hero__copy" initial="hidden" animate="show" variants={stagger(0.08, 0.05)}>
            <m.div variants={fadeUp}>
              <Sticker tone="yellow" tilt={-3}>A before_send_span hook · Sentry Python SDK</Sticker>
            </m.div>
            <m.h1 id="hero-title" className="hero__title" variants={fadeUp}>
              What should this agent run <span className="gradient-text">have cost?</span>
            </m.h1>
            <m.p className="hero__lede" variants={fadeUp}>
              Sentry shows what an agent run cost. Parline works out what it <em>should</em> have cost (par: the median
              of your clean runs) and which span the rest went to. Drag the line and watch it judge.
            </m.p>
            <m.div className="hero__ctas" variants={fadeUp}>
              <Button href={START_URL} variant="primary" size="lg" magnetic iconRight={<ArrowRight size={18} />}>
                Start onboarding
              </Button>
              <Button href="#playground" variant="secondary" size="lg" icon={<Sparkles size={17} />}>
                Open the playground
              </Button>
            </m.div>
            <m.div className="hero__oneline" variants={fadeUp}>
              <code className="hero__code">
                sentry_sdk.init(dsn=…, <span className="hero__hl">{ONE_LINE}</span>)
              </code>
              <CopyButton text={ONE_LINE} label="the one line" />
            </m.div>
            <m.ul className="hero__trust" variants={fadeUp} aria-label="Guarantees">
              <li><Sticker tone="mint" tilt={2}>no LLM judge</Sticker></li>
              <li><Sticker tone="pink" tilt={-2}>never raises</Sticker></li>
              <li><Sticker tone="paper" tilt={3}>MIT</Sticker></li>
            </m.ul>
          </m.div>
          <m.div
            className="hero__stage card screen"
            initial={{ opacity: 0, y: 34, rotate: 1.5 }}
            animate={{ opacity: 1, y: 0, rotate: 0 }}
            transition={{ ...spring.soft, delay: 0.15 }}
          >
            <ParField />
          </m.div>
        </div>
      </section>
      <Band tone="violet" edge="zigzag" as="div" className="hero__ticker">
        <Marquee label="Attributes Parline wrote on the demo trace's spans">
          {TICKER.map(([k, v]) => (
            <span className="ticker-item" key={k}>
              <code>{k}</code>
              <b>{v}</b>
            </span>
          ))}
        </Marquee>
      </Band>
    </>
  );
}
