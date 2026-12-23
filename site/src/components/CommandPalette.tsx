import { Moon, Pause, Play, Search, Sun } from "lucide-react";
import { AnimatePresence } from "motion/react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import type { Command } from "../lib/commands";
import { applyTheme } from "../lib/theme";
import { useTheme } from "../lib/useTheme";
import { useMotionPause } from "../motion/MotionPause";
import "./CommandPalette.css";

/*
 * The ⌘K palette's always-loaded part: the trigger button, the global shortcut (⌘K on Apple
 * platforms, Ctrl+K everywhere), and the modal bookkeeping. While open, the page behind
 * (#root) is inert and does not scroll; on close, focus goes back where it was unless the
 * command moved it on purpose (a jump lands on the section's heading). The dialog itself is
 * a separate chunk, fetched on first open.
 */

const Dialog = lazy(() => import("./CommandPaletteDialog"));

const isApple = () => typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent);

export function CommandPalette({
  commands, className, placeholder = "Jump to a section, load a run, run the CI gate…",
}: { commands: Command[]; className?: string; placeholder?: string }) {
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLElement | null>(null);
  const openRef = useRef(open);
  const shortcut = useMemo(() => (isApple() ? "⌘K" : "Ctrl K"), []);

  useEffect(() => {
    openRef.current = open;
  }, [open]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey || e.key.toLowerCase() !== "k") return;
      e.preventDefault();
      if (!openRef.current && document.activeElement instanceof HTMLElement) opener.current = document.activeElement;
      setOpen((o) => !o);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // A real modal: the page behind is inert (no focus, out of the accessibility tree) and still.
  useEffect(() => {
    if (!open) return;
    const root = document.getElementById("root");
    root?.setAttribute("inert", "");
    const html = document.documentElement;
    const overflow = html.style.overflow;
    html.style.overflow = "hidden";
    return () => {
      root?.removeAttribute("inert");
      html.style.overflow = overflow;
    };
  }, [open]);

  const close = (then?: () => void) => {
    setOpen(false);
    const back = opener.current;
    // after the dialog is gone and #root is interactive again
    requestAnimationFrame(() => {
      then?.();
      const focused = document.activeElement;
      if (!focused || focused === document.body) back?.focus();
    });
  };

  return (
    <>
      <button
        type="button"
        className={["cmdk-btn", className].filter(Boolean).join(" ")}
        aria-label={`Command palette (${shortcut})`}
        aria-keyshortcuts="Meta+K Control+K"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={(e) => {
          opener.current = e.currentTarget;
          setOpen(true);
        }}
      >
        <Search size={15} aria-hidden="true" />
        <kbd className="cmdk-kbd" aria-hidden="true">{shortcut}</kbd>
      </button>
      <AnimatePresence>
        {open && (
          <Suspense fallback={null}>
            <Dialog commands={commands} placeholder={placeholder} onClose={close} />
          </Suspense>
        )}
      </AnimatePresence>
    </>
  );
}

/** The settings both pages offer: theme and the page's motion pause. */
export function useSettingsCommands(): Command[] {
  const theme = useTheme();
  const { paused, setPaused } = useMotionPause();
  return useMemo(() => {
    const next = theme === "dark" ? "light" : "dark";
    return [
      {
        id: "theme", group: "Settings", label: `Switch to ${next} theme`, hint: "theme",
        keywords: ["theme", "dark", "light", "mode", "colours"], icon: next === "light" ? Sun : Moon,
        run: () => applyTheme(next),
      },
      {
        id: "motion", group: "Settings", label: paused ? "Resume background motion" : "Pause background motion",
        hint: "motion", keywords: ["animation", "reduce", "still", "motion"], icon: paused ? Play : Pause,
        run: () => setPaused(!paused),
      },
    ];
  }, [theme, paused, setPaused]);
}
