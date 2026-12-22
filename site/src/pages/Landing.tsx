import { lazy, startTransition, Suspense, useCallback, useEffect, useState } from "react";
import { Hero } from "../sections/Hero";
import { Nav, type NavLink } from "../sections/Nav";

const LINKS: NavLink[] = [
  { id: "how", label: "How it works" },
  { id: "playground", label: "Playground" },
  { id: "inspector", label: "In Sentry" },
  { id: "statement", label: "Statement" },
  { id: "market", label: "Market marks" },
];

// Below the hero lives in its own chunk (code-split): the first paint ships nav + hero only.
const LandingRest = lazy(() => import("./LandingRest"));
const LandingFooter = lazy(() => import("./LandingRest").then((mod) => ({ default: mod.Footer })));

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

/** Below-the-fold sections load and mount right after the first paint, as a transition:
 * React renders them in interruptible slices instead of one long task that blocks input. */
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
  const [mounted, setMounted] = useState(false);
  const onMounted = useCallback(() => setMounted(true), []);
  useHashScroll(mounted);
  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <Nav links={LINKS} ready={mounted} />
      <main id="main">
        <Hero />
        {ready && (
          <Suspense fallback={null}>
            <LandingRest onMounted={onMounted} />
          </Suspense>
        )}
      </main>
      {ready && (
        <Suspense fallback={null}>
          <LandingFooter />
        </Suspense>
      )}
    </>
  );
}
