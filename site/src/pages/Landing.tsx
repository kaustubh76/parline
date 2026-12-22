import { startTransition, useEffect, useState } from "react";
import { ClosingCta, Footer } from "../sections/Closing";
import { Detector } from "../sections/Detector";
import { Guarantees } from "../sections/Guarantees";
import { Hero } from "../sections/Hero";
import { HowItWorks } from "../sections/HowItWorks";
import { Issues } from "../sections/Issues";
import { MarketMarks } from "../sections/MarketMarks";
import { Nav, type NavLink } from "../sections/Nav";
import { Playground } from "../sections/Playground";
import { Problem } from "../sections/Problem";
import { SpanInspector } from "../sections/SpanInspector";
import { Statement } from "../sections/Statement";

const LINKS: NavLink[] = [
  { id: "how", label: "How it works" },
  { id: "playground", label: "Playground" },
  { id: "inspector", label: "In Sentry" },
  { id: "statement", label: "Statement" },
  { id: "market", label: "Market marks" },
];

/** The page renders after the script loads, so the browser's own jump to #section finds
 * nothing: do it once the sections exist (links like /#playground from the onboarding). */
function useHashScroll(ready: boolean) {
  useEffect(() => {
    if (!ready) return;
    const id = decodeURIComponent(window.location.hash.slice(1));
    if (!id || id.includes("=")) return; // #run=… is the playground's share link
    const raf = requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView());
    return () => cancelAnimationFrame(raf);
  }, [ready]);
}

/** Below-the-fold sections mount right after the first paint, as a transition: React
 * renders them in interruptible slices instead of one long task that blocks input. */
function useDeferredMount(): boolean {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const raf = requestAnimationFrame(() => startTransition(() => setReady(true)));
    return () => cancelAnimationFrame(raf);
  }, []);
  return ready;
}

export function Landing() {
  const ready = useDeferredMount();
  useHashScroll(ready);
  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <Nav links={LINKS} ready={ready} />
      <main id="main">
        <Hero />
        <Problem />
        <HowItWorks />
        {ready && (
          <>
            <Playground />
            <SpanInspector />
            <Issues />
            <Statement />
            <Detector />
            <MarketMarks />
            <Guarantees />
            <ClosingCta />
          </>
        )}
      </main>
      {ready && <Footer />}
    </>
  );
}
