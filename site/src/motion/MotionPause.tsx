import { Pause } from "lucide-react";
import { useReducedMotion } from "motion/react";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { loadState, saveState } from "../lib/storage";

/**
 * One switch for everything that moves on its own (dot field, marquee, band edges, hints):
 * WCAG 2.2.2 asks for a way to pause motion that starts by itself and lasts over 5 seconds.
 * Motion the user starts (a drag, a press, a scroll-driven story) is not ambient and keeps
 * working. The choice is remembered, and CSS animations hold their frame via
 * html[data-motion="paused"] (base.css).
 */

const KEY = "motion-paused";
const VERSION = 1;
const isBool = (v: unknown): v is boolean => typeof v === "boolean";

interface MotionPauseValue {
  paused: boolean;
  setPaused: (paused: boolean) => void;
}

const Ctx = createContext<MotionPauseValue>({ paused: false, setPaused: () => undefined });

export function MotionPauseProvider({ children }: { children: ReactNode }) {
  const [paused, setPausedState] = useState(() => loadState(KEY, VERSION, isBool) ?? false);
  const setPaused = useCallback((p: boolean) => {
    setPausedState(p);
    saveState(KEY, VERSION, p);
  }, []);
  useEffect(() => {
    document.documentElement.dataset.motion = paused ? "paused" : "running";
  }, [paused]);
  const value = useMemo(() => ({ paused, setPaused }), [paused, setPaused]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useMotionPause(): MotionPauseValue {
  return useContext(Ctx);
}

/** True when ambient motion may run: not paused by the user, no reduced-motion preference. */
export function useAmbient(): boolean {
  const { paused } = useContext(Ctx);
  const reduced = useReducedMotion();
  return !paused && !reduced;
}

export function MotionToggle({ className }: { className?: string }) {
  const { paused, setPaused } = useMotionPause();
  return (
    <button
      type="button"
      className={["icon-btn", className].filter(Boolean).join(" ")}
      aria-pressed={paused}
      aria-label="Pause background motion"
      title={paused ? "Background motion paused" : "Pause background motion"}
      onClick={() => setPaused(!paused)}
    >
      <Pause size={16} aria-hidden="true" />
    </button>
  );
}
