import { OctagonAlert, RotateCw, TrendingUp, TriangleAlert } from "lucide-react";
import { m } from "motion/react";
import { useState, type ReactNode } from "react";
import { Section } from "../components/Section";
import { evaluate, presetState } from "../lib/playground";
import { fadeUp, reveal, spring, stagger } from "../lib/motion";
import "./Issues.css";

interface IssueCard {
  id: string;
  name: string;
  level: "error" | "warning";
  icon: ReactNode;
  trigger: string;
  title: string;
  titleNote: string;
  fingerprint: string[];
  opensOn: string;
}

function cards(): IssueCard[] {
  const blind = evaluate(presetState("blind")).issue;
  const over = evaluate(presetState("retry-storm")).issue;
  return [
    {
      id: "blind", name: "Blind spend", level: "error", icon: <OctagonAlert size={20} />,
      trigger: "A run whose path broke, and that spent money on priced calls.",
      title: blind?.title ?? "", titleNote: "from the playground's Blind spend run",
      fingerprint: blind?.fingerprint ?? [], opensOn: "the most expensive model call",
    },
    {
      id: "over", name: "Over par", level: "warning", icon: <TriangleAlert size={20} />,
      trigger: "A successful run at ≥ 2× a firm par (5+ clean runs behind it). Grouped by its dominant cause.",
      title: over?.title ?? "", titleNote: "from the playground's Retry storm run",
      fingerprint: over?.fingerprint ?? [], opensOn: "the span carrying most of the excess",
    },
    {
      id: "regression", name: "Spend Regression", level: "warning", icon: <TrendingUp size={20} />,
      trigger: "A release whose spend per successful run is confidently up: the 90% interval's lower bound above +15%.",
      title: "Spend Regression [agent/task]: spend per successful run +x% in <release>", titleNote: "the title template",
      fingerprint: ["parline-regression", "<agent>", "<task>", "<release>"], opensOn: "the agent span that ran the check",
    },
  ];
}

function FlipCard({ card }: { card: IssueCard }) {
  const [flipped, setFlipped] = useState(false);
  return (
    <m.li variants={fadeUp} className={`iss iss--${card.level}`}>
      <m.div className="iss__inner" animate={{ rotateY: flipped ? 180 : 0 }} transition={spring.soft}>
        <div className="iss__face iss__front" aria-hidden={flipped}>
          <span className="iss__icon" aria-hidden="true">{card.icon}</span>
          <span className="iss__level">{card.level}</span>
          <h3 className="iss__name">{card.name}</h3>
          <p className="muted">{card.trigger}</p>
        </div>
        <div className="iss__face iss__back" aria-hidden={!flipped}>
          <span className="iss__k">title <span className="muted">({card.titleNote})</span></span>
          <p className="iss__title mono">{card.title}</p>
          <span className="iss__k">fingerprint</span>
          <p className="iss__fp">{card.fingerprint.map((f, i) => <code key={`${f}-${i}`}>{f}</code>)}</p>
          <span className="iss__k">opens on</span>
          <p className="muted">{card.opensOn}</p>
        </div>
      </m.div>
      <button type="button" className="iss__flip" aria-pressed={flipped} onClick={() => setFlipped((f) => !f)}>
        <RotateCw size={14} aria-hidden="true" /> {flipped ? "Back" : "Show the issue"}
        <span className="sr-only">: {card.name}</span>
      </button>
    </m.li>
  );
}

export function Issues() {
  const all = cards();
  return (
    <Section
      id="issues"
      eyebrow="Issues"
      title={<>Three issues, each about <span className="gradient-text">money.</span></>}
      lede={<>Captured as Sentry issues with <code>logger: parline</code>, an explicit fingerprint and a trace link, so each one opens on the span that matters. Path problems stay attributes: the money issues are the product.</>}
    >
      <m.ul className="iss-grid" variants={stagger(0.1)} {...reveal}>
        {all.map((c) => <FlipCard key={c.id} card={c} />)}
      </m.ul>
    </Section>
  );
}
