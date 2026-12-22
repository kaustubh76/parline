import { m } from "motion/react";
import { Card } from "../components/Card";
import { fadeUp, reveal, stagger } from "../lib/motion";
import "./Problem.css";

const GAPS = [
  {
    big: "$0.00",
    title: "A price list, not a price",
    body: "Sentry prices a call by looking its model name up. Local, self-hosted, renamed and brand-new models don't match, so their cost reads zero.",
  },
  {
    big: "?",
    title: "What it cost, never what it should have",
    body: "A run that loops three times and a clean run look alike on a cost chart. One bar is just taller, and nothing says why.",
  },
  {
    big: "$ / ✓",
    title: "Nobody watches spend per success",
    body: "A release that makes each run cheaper but fails more often looks like a win on every cost chart. Regression issues watch latency, not this.",
  },
];

export function Problem() {
  return (
    <section className="problem" aria-labelledby="problem-title">
      <h2 id="problem-title" className="sr-only">What Sentry's cost view leaves open</h2>
      <m.div className="container problem__grid" variants={stagger(0.1)} {...reveal}>
        {GAPS.map((g) => (
          <m.div key={g.title} variants={fadeUp}>
            <Card className="problem__card">
              <span className="problem__big" aria-hidden="true">{g.big}</span>
              <h3 className="problem__title">{g.title}</h3>
              <p className="muted">{g.body}</p>
            </Card>
          </m.div>
        ))}
      </m.div>
    </section>
  );
}
