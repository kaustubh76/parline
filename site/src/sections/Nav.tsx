import { ArrowRight, Code, Menu, X } from "lucide-react";
import { AnimatePresence, m, useScroll, useSpring } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { Button } from "../components/Button";
import { CommandPalette } from "../components/CommandPalette";
import { Logo } from "../components/Logo";
import { ThemeToggle } from "../components/ThemeToggle";
import { REPO_URL, START_URL } from "../config";
import type { Command } from "../lib/commands";
import { spring } from "../lib/motion";
import { MotionToggle } from "../motion/MotionPause";
import "./Nav.css";

export interface NavLink {
  id: string;
  label: string;
}

/** The section under a line just below the floating nav. Position-based on purpose: tall
 * sections (the 320vh scroll story) would win an intersection-ratio contest they shouldn't.
 * Measured at most once per frame while scrolling. */
function useActiveSection(ids: string[], ready: boolean): string | null {
  const [active, setActive] = useState<string | null>(null);
  useEffect(() => {
    let raf = 0;
    const measure = () => {
      raf = 0;
      const line = 140;
      let current: string | null = null;
      for (const id of ids) {
        const r = document.getElementById(id)?.getBoundingClientRect();
        if (r && r.top <= line && r.bottom > line) current = id;
      }
      setActive(current);
    };
    const schedule = () => {
      if (!raf) raf = requestAnimationFrame(measure);
    };
    schedule();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
    };
  }, [ids, ready]); // re-measure once deferred sections exist
  return active;
}

export function Nav({ links, home = "#top", ready = true, commands }: { links: NavLink[]; home?: string; ready?: boolean; commands?: Command[] }) {
  const [scrolled, setScrolled] = useState(false);
  const [open, setOpen] = useState(false);
  const ids = useMemo(() => links.map((l) => l.id), [links]);
  const active = useActiveSection(ids, ready);
  // The page's progress, drawn as a par line filling along the bar (transform only).
  const { scrollYProgress } = useScroll();
  const progress = useSpring(scrollYProgress, { stiffness: 260, damping: 40, restDelta: 0.001 });

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <header className={`nav${scrolled ? " is-scrolled" : ""}`}>
      <div className="container nav__inner">
        <a href={home} className="nav__brand" aria-label="Parline, home">
          <Logo size={30} />
        </a>
        <nav aria-label="Sections" className="nav__links">
          {links.map((l) => (
            <a key={l.id} href={`#${l.id}`} className={`nav__link${active === l.id ? " is-active" : ""}`} aria-current={active === l.id ? "location" : undefined}>
              {active === l.id && <m.span layoutId="nav-active" className="nav__pill" transition={spring.snappy} />}
              <span>{l.label}</span>
            </a>
          ))}
        </nav>
        <div className="nav__actions">
          {REPO_URL && (
            <Button href={REPO_URL} external variant="ghost" size="sm" icon={<Code size={16} />}>Source</Button>
          )}
          {commands && <CommandPalette commands={commands} />}
          <MotionToggle className="nav__motion" />
          <ThemeToggle />
          <Button href={START_URL} variant="primary" size="sm" iconRight={<ArrowRight size={15} />} className="nav__cta">
            Get started
          </Button>
          <button type="button" className="icon-btn nav__menu" aria-expanded={open} aria-controls="nav-sheet" aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen((o) => !o)}>
            {open ? <X size={18} aria-hidden="true" /> : <Menu size={18} aria-hidden="true" />}
          </button>
        </div>
        <m.span className="nav__progress" style={{ scaleX: progress }} aria-hidden="true" />
      </div>
      <AnimatePresence>
        {open && (
          <m.div
            id="nav-sheet"
            className="nav__sheet"
            initial={{ opacity: 0, y: -12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -12 }}
            transition={spring.snappy}
          >
            <nav aria-label="Sections" className="container nav__sheet-links">
              {links.map((l, i) => (
                <m.a
                  key={l.id}
                  href={`#${l.id}`}
                  onClick={() => setOpen(false)}
                  initial={{ opacity: 0, x: -10 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ ...spring.snappy, delay: 0.03 * i }}
                >
                  {l.label}
                </m.a>
              ))}
              <Button href={START_URL} variant="primary" iconRight={<ArrowRight size={16} />}>Get started</Button>
            </nav>
          </m.div>
        )}
      </AnimatePresence>
    </header>
  );
}
