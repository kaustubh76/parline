import { useEffect } from "react";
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
function useHashScroll() {
  useEffect(() => {
    const id = decodeURIComponent(window.location.hash.slice(1));
    if (!id || id.includes("=")) return; // #run=… is the playground's share link
    const raf = requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView());
    return () => cancelAnimationFrame(raf);
  }, []);
}

export function Landing() {
  useHashScroll();
  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <Nav links={LINKS} />
      <main id="main">
        <Hero />
        <Problem />
        <HowItWorks />
        <Playground />
        <SpanInspector />
        <Issues />
        <Statement />
        <Detector />
        <MarketMarks />
        <Guarantees />
        <ClosingCta />
      </main>
      <Footer />
    </>
  );
}
