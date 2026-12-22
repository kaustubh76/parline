import { Bot, Gauge, Layers } from "lucide-react";
import { m } from "motion/react";
import { Card } from "../components/Card";
import { Section } from "../components/Section";
import { fadeUp, reveal, stagger } from "../lib/motion";
import "./HowItWorks.css";

const STEPS = [
  {
    icon: Bot,
    title: "Your agent emits spans",
    body: "Model calls, tool calls and the run itself, on Sentry's gen_ai conventions. Label each run with its task so par compares like with like.",
    code: '"parline.task": "release_lookup"',
  },
  {
    icon: Gauge,
    title: "Parline judges the run",
    body: "Inside before_send_span: what each tool really returned, every call marked to market, par learned from clean runs only, the excess split into five causes.",
    code: "before_send_span=Parline()",
  },
  {
    icon: Layers,
    title: "Sentry holds the answer",
    body: "parline.* attributes on the spans for Explore, dashboards and alerts; Blind spend, Over par and Spend Regression issues; a release statement for CI.",
    code: "sum(tags[parline.over_par.usd,number])",
  },
];

export function HowItWorks() {
  return (
    <Section
      id="how"
      eyebrow="How it works"
      title={<>Extends Sentry. <span className="gradient-text">Replaces nothing.</span></>}
      lede="No server, no database, no extra service, no LLM judge. Every number can be recomputed from the spans and a dated price snapshot."
    >
      <m.ol className="how" variants={stagger(0.14)} {...reveal}>
        {STEPS.map((s, i) => (
          <m.li key={s.title} variants={fadeUp} className="how__step">
            <Card className="how__card">
              <div className="how__top">
                <span className="how__icon"><s.icon size={20} aria-hidden="true" /></span>
                <span className="how__num mono">0{i + 1}</span>
              </div>
              <h3 className="how__title">{s.title}</h3>
              <p className="muted">{s.body}</p>
              <code className="how__code">{s.code}</code>
            </Card>
            {i < STEPS.length - 1 && (
              <m.span className="how__link" aria-hidden="true" variants={{ hidden: { scaleX: 0 }, show: { scaleX: 1, transition: { duration: 0.8, ease: [0.16, 1, 0.3, 1], delay: 0.3 } } }} />
            )}
          </m.li>
        ))}
      </m.ol>
    </Section>
  );
}
