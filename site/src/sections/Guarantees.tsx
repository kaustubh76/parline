import { ChevronDown, Cpu, Gauge, Lock, MemoryStick, Ruler, ShieldCheck } from "lucide-react";
import { m } from "motion/react";
import { Card } from "../components/Card";
import { Section } from "../components/Section";
import { fadeUp, reveal, stagger } from "../lib/motion";
import "./Guarantees.css";

const GUARANTEES = [
  { icon: ShieldCheck, title: "Never breaks your app", body: "The hook never raises and never corrupts a span: writes land in one update at the end, and any internal error leaves the span exactly as it arrived." },
  { icon: Lock, title: "No re-entrancy deadlock", body: "Spans created while Parline works pass straight through; the lock never covers pricing, I/O or issue capture." },
  { icon: Cpu, title: "No stray spans", body: "Live price fetches run on a worker thread in an isolated scope: zero extra spans during a run, tested." },
  { icon: MemoryStick, title: "Bounded memory", body: "2,000 traces, 5,000 conversations, 1,000 steps per trace. State on disk is written atomically; a torn file is quarantined." },
  { icon: Ruler, title: "Never invents a cost", body: "Unknown models stay unpriced. The resolver refuses cross-size matches and bare family names." },
  { icon: Gauge, title: "Measured, not assumed", body: "What the design relies on about SDK 3.1 and sentry.io was verified on the real thing first (ADR-0001)." },
];

const LIMITS = [
  ["Model tokens only", "Tool fees, search APIs and GPU time are not priced; cached-input discounts are not applied. The market is OpenRouter's host list."],
  ["Par needs a task label", "Mixed tasks under one label give a meaningless par."],
  ["Sub-agents are their own runs", "A sub-agent has its own par and ledger and is one step of its parent's path; its cost is not added to the parent's ledger."],
  ["State is per process", "A run split across processes is judged on this process's spans."],
  ["Outcome rules are rules", "Tool outcome classification is rule-based; a domain-specific 'empty' needs a custom classifier."],
  ["It observes, it doesn't stop", "Parline reports what a run cost and why. It does not cut a run short."],
];

export function Guarantees() {
  return (
    <Section
      id="guarantees"
      eyebrow="Engineering"
      title={<>Safe to put in <span className="gradient-text">production.</span></>}
      lede="A hook runs inside your app on every span. These are the promises it keeps, and the things it deliberately doesn't do."
    >
      <m.ul className="gua" variants={stagger(0.06)} {...reveal}>
        {GUARANTEES.map((g) => (
          <m.li key={g.title} variants={fadeUp}>
            <Card className="gua__card">
              <g.icon size={20} aria-hidden="true" className="gua__icon" />
              <h3 className="gua__title">{g.title}</h3>
              <p className="muted">{g.body}</p>
            </Card>
          </m.li>
        ))}
      </m.ul>
      <div className="lim">
        <h3 className="lim__h">Limits, stated plainly</h3>
        {LIMITS.map(([title, body]) => (
          <details key={title} className="lim__item">
            <summary>
              <span>{title}</span>
              <ChevronDown size={16} aria-hidden="true" className="lim__chev" />
            </summary>
            <p className="muted">{body}</p>
          </details>
        ))}
      </div>
    </Section>
  );
}
