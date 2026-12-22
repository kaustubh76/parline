import { ArrowLeft, ArrowRight, OctagonAlert, RotateCw, TrendingUp, TriangleAlert } from "lucide-react";
import { m, useMotionValue, useReducedMotion, useTransform, type PanInfo } from "motion/react";
import { useState, type ReactNode } from "react";
import { Button } from "../components/Button";
import { Hint } from "../components/Hint";
import { Section } from "../components/Section";
import { evaluate, presetState } from "../lib/playground";
import { spring } from "../lib/motion";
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

const TONE: Record<string, string> = { blind: "pink", over: "yellow", regression: "mint" };
/** Where each depth of the deck rests: lower cards peek out below, slightly turned. */
const REST = [
  { y: 0, scale: 1, rotate: 0 },
  { y: 18, scale: 0.95, rotate: 3.5 },
  { y: 34, scale: 0.9, rotate: -4 },
];

interface DeckCardProps {
  card: IssueCard;
  depth: number;
  flipped: boolean;
  onFlip: () => void;
  onFling: (dir: 1 | -1) => void;
}

/** One card. Only the top one is live: drag it sideways and let go (or fling it) to send it
 * to the back; tap "Show the issue" to turn it over. The rest wait, inert. */
function DeckCard({ card, depth, flipped, onFlip, onFling }: DeckCardProps) {
  const top = depth === 0;
  const reduced = useReducedMotion();
  const x = useMotionValue(0);
  const tilt = useTransform(x, [-240, 240], [-16, 16]);
  const rest = REST[depth] ?? REST[REST.length - 1] ?? { y: 0, scale: 1, rotate: 0 };
  const end = (_: unknown, info: PanInfo) => {
    if (Math.abs(info.offset.x) > 110 || Math.abs(info.velocity.x) > 650) onFling(info.offset.x < 0 ? 1 : -1);
  };
  return (
    <m.li
      className={`deckcard deckcard--${TONE[card.id] ?? "paper"}`}
      style={{ zIndex: 10 - depth }}
      initial={false}
      animate={rest}
      transition={spring.soft}
      inert={!top}
      aria-hidden={!top}
    >
      <m.div
        className="deckcard__drag"
        drag={top && !reduced ? "x" : false}
        dragSnapToOrigin
        dragElastic={0.7}
        onDragEnd={end}
        whileDrag={{ scale: 1.03 }}
        style={top ? { x, rotate: tilt } : undefined}
      >
        <m.div className="deckcard__inner" initial={false} animate={{ rotateY: flipped ? 180 : 0 }} transition={spring.soft}>
          <div className="deckcard__face deckcard__front" aria-hidden={flipped}>
            <span className="deckcard__icon" aria-hidden="true">{card.icon}</span>
            <span className={`deckcard__level deckcard__level--${card.level}`}>{card.level}</span>
            <h3 className="deckcard__name">{card.name}</h3>
            <p className="deckcard__trigger">{card.trigger}</p>
          </div>
          <div className="deckcard__face deckcard__back" aria-hidden={!flipped}>
            <span className="deckcard__k">title <span className="deckcard__note">({card.titleNote})</span></span>
            <p className="deckcard__title mono">{card.title}</p>
            <span className="deckcard__k">fingerprint</span>
            <p className="deckcard__fp">{card.fingerprint.map((f, i) => <code key={`${f}-${i}`}>{f}</code>)}</p>
            <span className="deckcard__k">opens on</span>
            <p className="deckcard__opens">{card.opensOn}</p>
          </div>
        </m.div>
      </m.div>
      <button type="button" className="deckcard__flip" aria-pressed={flipped} onClick={onFlip}>
        <RotateCw size={14} aria-hidden="true" /> {flipped ? "Back" : "Show the issue"}
        <span className="sr-only">: {card.name}</span>
      </button>
    </m.li>
  );
}

export function Issues() {
  const all = cards();
  const [order, setOrder] = useState(() => all.map((c) => c.id));
  const [flipped, setFlipped] = useState(false);
  const [touched, setTouched] = useState(false);
  const topId = order[0];
  const top = all.find((c) => c.id === topId);
  const cycle = (dir: 1 | -1) => {
    setFlipped(false);
    setTouched(true);
    setOrder((o) => (dir === 1 ? [...o.slice(1), ...o.slice(0, 1)] : [...o.slice(-1), ...o.slice(0, -1)]));
  };
  const position = all.findIndex((c) => c.id === topId) + 1;

  return (
    <Section
      id="issues"
      eyebrow="Issues"
      title="Three issues, each about money."
      lede={<>Captured as Sentry issues with <code>logger: parline</code>, an explicit fingerprint and a trace link, so each one opens on the span that matters. Path problems stay attributes: the money issues are the product.</>}
      edge="scallop"
      contain={false}
      hint={<Hint done={touched}>Swipe the deck, or turn a card over</Hint>}
    >
      <div className="deck-wrap">
        <ul className="deck" aria-label="Parline's issues, one card at a time">
          {[...order].reverse().map((id) => {
            const card = all.find((c) => c.id === id);
            if (!card) return null;
            const depth = order.indexOf(id);
            return (
              <DeckCard
                key={id}
                card={card}
                depth={depth}
                flipped={depth === 0 && flipped}
                onFlip={() => {
                  setTouched(true);
                  setFlipped((f) => !f);
                }}
                onFling={cycle}
              />
            );
          })}
        </ul>
        <div className="deck__controls">
          <Button variant="secondary" size="sm" icon={<ArrowLeft size={15} />} onClick={() => cycle(-1)}>Previous</Button>
          <span className="deck__count" aria-live="polite">
            <b className="tabular">{position}</b> / {all.length}<span className="deck__count-name"> · {top?.name}</span>
          </span>
          <Button variant="secondary" size="sm" iconRight={<ArrowRight size={15} />} onClick={() => cycle(1)}>Next</Button>
        </div>
      </div>
    </Section>
  );
}
