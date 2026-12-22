import { ArrowRight, Code, Sparkles } from "lucide-react";
import { m } from "motion/react";
import { Band } from "../components/Band";
import { Button } from "../components/Button";
import { Logo } from "../components/Logo";
import { Sticker } from "../components/Sticker";
import { REPO_URL, START_URL } from "../config";
import { MARKET } from "../lib/data";
import { fadeUp, reveal, stagger } from "../lib/motion";
import { DotField } from "../motion/DotField";
import "./Closing.css";

export function ClosingCta() {
  return (
    <Band tone="yellow" edge="zigzag" className="cta" aria-labelledby="cta-title">
      <DotField spacing={30} reach={170} />
      <div className="container cta__inner">
        <m.div className="cta__panel" variants={stagger(0.08)} {...reveal}>
          <m.span variants={fadeUp}><Sticker tone="pink" tilt={-4}>one line in sentry_sdk.init</Sticker></m.span>
          <m.h2 id="cta-title" className="cta__title" variants={fadeUp}>Add one line. See where the money went.</m.h2>
          <m.p className="cta__lede" variants={fadeUp}>A task label per run, and par, ledgers and issues land in your own Sentry. Nothing new to host.</m.p>
          <m.div className="cta__actions" variants={fadeUp}>
            <Button href={START_URL} variant="primary" size="lg" magnetic iconRight={<ArrowRight size={18} />}>Start onboarding</Button>
            <Button href="#playground" variant="secondary" size="lg" icon={<Sparkles size={17} />}>Open the playground</Button>
            {REPO_URL && <Button href={REPO_URL} external variant="ghost" size="lg" icon={<Code size={17} />}>Source</Button>}
          </m.div>
        </m.div>
      </div>
    </Band>
  );
}

export function Footer() {
  return (
    <footer className="foot">
      <div className="container foot__inner">
        <div className="foot__brand">
          <Logo size={26} />
          <p className="muted">What should this agent run have cost? A before_send_span hook for the Sentry Python SDK.</p>
        </div>
        <nav aria-label="Footer" className="foot__links">
          <a href="#how">How it works</a>
          <a href="#playground">Playground</a>
          <a href="#inspector">In Sentry</a>
          <a href="#statement">Statement</a>
          <a href={START_URL}>Get started</a>
          {REPO_URL && <a href={REPO_URL} target="_blank" rel="noopener noreferrer">Source</a>}
        </nav>
        <div className="foot__fine">
          <p>Built for the DEV × Sentry Agent Tracing Challenge, December 2026. MIT licence.</p>
          <p>Prices: OpenRouter's public models and endpoints API, snapshot of {MARKET.asof}.</p>
          <p>Parline is an independent project, not affiliated with or endorsed by Sentry. Sentry is a trademark of Functional Software, Inc.</p>
        </div>
      </div>
    </footer>
  );
}
