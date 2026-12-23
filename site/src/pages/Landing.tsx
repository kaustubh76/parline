import {
  ArrowRight, Bell, Bomb, Coins, Copy, FlaskConical, Gauge, GitBranch, Layers, Play, Route, ScanLine, Sparkles, TrendingUp,
} from "lucide-react";
import { useReducedMotion } from "motion/react";
import { lazy, startTransition, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useSettingsCommands } from "../components/CommandPalette";
import { useToast } from "../components/Toast";
import { START_URL } from "../config";
import { copyText } from "../lib/clipboard";
import { goToSection, sendCommand, type Command } from "../lib/commands";
import { PRESETS, presetState } from "../lib/playground";
import { sendToPlayground } from "../lib/runLink";
import { Hero } from "../sections/Hero";
import { Nav, type NavLink } from "../sections/Nav";

const LINKS: NavLink[] = [
  { id: "how", label: "How it works" },
  { id: "playground", label: "Playground" },
  { id: "inspector", label: "In Sentry" },
  { id: "statement", label: "Statement" },
  { id: "market", label: "Market marks" },
];

const ONE_LINE = "before_send_span=Parline()";

/** Where the palette can jump: every section, in page order. */
const SECTIONS: { id: string; label: string; icon: Command["icon"]; keywords: string[] }[] = [
  { id: "top", label: "The par line", icon: Gauge, keywords: ["hero", "top", "runs", "drag"] },
  { id: "xray", label: "X-ray: Sentry alone vs Parline", icon: ScanLine, keywords: ["trace", "scanner", "404", "hidden failure"] },
  { id: "how", label: "How it works", icon: Route, keywords: ["story", "span", "before_send_span"] },
  { id: "playground", label: "Ledger playground", icon: FlaskConical, keywords: ["waterfall", "waste", "detour", "bloat", "provider"] },
  { id: "inspector", label: "What lands in Sentry", icon: Layers, keywords: ["attributes", "write_cost", "inspector"] },
  { id: "issues", label: "Issues", icon: Bell, keywords: ["blind spend", "over par", "regression", "deck"] },
  { id: "statement", label: "Release statement and CI gate", icon: GitBranch, keywords: ["ci", "fail-above", "statement"] },
  { id: "detector", label: "Spend Regression detector", icon: TrendingUp, keywords: ["false alarms", "simulation", "trials"] },
  { id: "market", label: "Market marks", icon: Coins, keywords: ["prices", "hosts", "tokens", "openrouter"] },
  { id: "guarantees", label: "Try to break it", icon: Bomb, keywords: ["guarantees", "safety", "limits", "production"] },
];

function useLandingCommands(): Command[] {
  const toast = useToast();
  const settings = useSettingsCommands();
  const smooth = !useReducedMotion();
  return useMemo(() => [
    ...SECTIONS.map((s) => ({
      id: `go-${s.id}`, group: "Go to", label: s.label, hint: "section", keywords: s.keywords, icon: s.icon,
      run: () => goToSection(s.id, smooth),
    })),
    ...PRESETS.map((p) => ({
      id: `preset-${p.id}`, group: "Playground", label: `Load “${p.label}”`, hint: "example run",
      keywords: ["playground", "preset", p.hint], icon: Sparkles,
      run: () => sendToPlayground(presetState(p.id)),
    })),
    {
      id: "run-ci", group: "Do", label: "Run the CI gate", hint: "exit 3?", keywords: ["statement", "fail-above", "pipeline"],
      icon: Play, run: () => sendCommand("run-ci"),
    },
    {
      id: "copy", group: "Do", label: "Copy the one line", hint: ONE_LINE, keywords: ["before_send_span", "install", "init"],
      icon: Copy, run: () => {
        void copyText(ONE_LINE).then((ok) => toast.show(ok ? `Copied ${ONE_LINE}` : "Couldn't copy: select it in the hero", ok ? "success" : "info"));
      },
    },
    {
      id: "start", group: "Do", label: "Start onboarding", hint: "/start/", keywords: ["get started", "setup", "install"],
      icon: ArrowRight, run: () => window.location.assign(START_URL),
    },
    ...settings,
  ], [toast, settings, smooth]);
}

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
  const commands = useLandingCommands();
  return (
    <>
      <a className="skip-link" href="#main">Skip to content</a>
      <Nav links={LINKS} ready={mounted} commands={commands} />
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
