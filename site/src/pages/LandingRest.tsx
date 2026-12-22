import { useEffect } from "react";
import { ClosingCta, Footer } from "../sections/Closing";
import { Detector } from "../sections/Detector";
import { Guarantees } from "../sections/Guarantees";
import { HowItWorks } from "../sections/HowItWorks";
import { Issues } from "../sections/Issues";
import { MarketMarks } from "../sections/MarketMarks";
import { Playground } from "../sections/Playground";
import { Problem } from "../sections/Problem";
import { SpanInspector } from "../sections/SpanInspector";
import { Statement } from "../sections/Statement";
import { TraceSection } from "../sections/TraceSection";

/**
 * Everything below the hero, as its own chunk: the first paint ships only the nav and the
 * hero, and this arrives right after it (Landing.tsx). `onMounted` tells the page the
 * sections exist, so hash links and the nav's active-section tracking can find them.
 */
export default function LandingRest({ onMounted }: { onMounted: () => void }) {
  useEffect(() => {
    onMounted();
  }, [onMounted]);
  return (
    <>
      <TraceSection />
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
    </>
  );
}

export { Footer };
