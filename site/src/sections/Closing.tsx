import { ArrowRight, Code, Sparkles } from "lucide-react";
import { m } from "motion/react";
import { Button } from "../components/Button";
import { Logo } from "../components/Logo";
import { REPO_URL, START_URL } from "../config";
import { MARKET } from "../lib/data";
import { fadeUp, reveal, stagger } from "../lib/motion";
import "./Closing.css";

export function ClosingCta() {
  return (
    <section className="cta" aria-labelledby="cta-title">
      <div className="container">
        <m.div className="cta__panel" variants={stagger(0.08)} {...reveal}>
          <m.h2 id="cta-title" className="cta__title" variants={fadeUp}>Add one line. See where the money went.</m.h2>
          <m.p className="cta__lede" variants={fadeUp}>One line in sentry_sdk.init and a task label per run: par, ledgers and issues land in your own Sentry.</m.p>
          <m.div className="cta__actions" variants={fadeUp}>
            <Button href={START_URL} variant="primary" size="lg" magnetic iconRight={<ArrowRight size={18} />}>Start onboarding</Button>
            <Button href="#playground" variant="secondary" size="lg" icon={<Sparkles size={17} />}>Open the playground</Button>
            {REPO_URL && <Button href={REPO_URL} external variant="ghost" size="lg" icon={<Code size={17} />}>Source</Button>}
          </m.div>
        </m.div>
      </div>
    </section>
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
