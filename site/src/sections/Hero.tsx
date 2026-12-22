import { ArrowRight, FlaskConical, ShieldCheck, Sparkles } from "lucide-react";
import { m, useReducedMotion, useScroll, useTransform } from "motion/react";
import { useRef } from "react";
import { Button } from "../components/Button";
import { CopyButton } from "../components/CopyButton";
import { START_URL } from "../config";
import { DEMO, heroTrace } from "../lib/data";
import { fadeUp, stagger } from "../lib/motion";
import { TraceStream } from "./TraceStream";
import "./Hero.css";

const ONE_LINE = "before_send_span=Parline()";

export function Hero() {
  const card = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion();
  const { scrollYProgress } = useScroll({ target: card, offset: ["start end", "start 45%"] });
  const rotateX = useTransform(scrollYProgress, [0, 1], [10, 0]);
  const scale = useTransform(scrollYProgress, [0, 1], [0.95, 1]);

  return (
    <section className="hero" id="top" aria-labelledby="hero-title">
      <div className="hero__aurora" aria-hidden="true">
        <span className="hero__blob hero__blob--a" />
        <span className="hero__blob hero__blob--b" />
        <span className="hero__blob hero__blob--c" />
        <span className="hero__grid" />
      </div>
      <m.div className="container hero__copy" initial="hidden" animate="show" variants={stagger(0.09, 0.1)}>
        <m.span className="eyebrow" variants={fadeUp}>A before_send_span hook for the Sentry Python SDK</m.span>
        <m.h1 id="hero-title" className="hero__title" variants={fadeUp}>
          What should this agent run <span className="gradient-text">have cost?</span>
        </m.h1>
        <m.p className="hero__lede" variants={fadeUp}>
          Sentry tells you what an agent run cost. Parline tells you what it <em>should</em> have cost, and which span
          the rest of the money went to. No server, no database: one line in <code>sentry_sdk.init</code>.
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
          <li><FlaskConical size={14} aria-hidden="true" /> Deterministic: no LLM judge</li>
          <li><ShieldCheck size={14} aria-hidden="true" /> Never raises in your app</li>
          <li><span aria-hidden="true">⚖</span> MIT licensed</li>
        </m.ul>
      </m.div>
      <div className="container hero__stage">
        <m.div
          ref={card}
          className="hero__card"
          style={reduced ? undefined : { rotateX, scale, transformPerspective: 1400 }}
          initial={{ opacity: 0, y: 40 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 1, ease: [0.16, 1, 0.3, 1], delay: 0.35 }}
        >
          <TraceStream trace={heroTrace()} source={DEMO.trace_set.source} />
        </m.div>
      </div>
    </section>
  );
}
