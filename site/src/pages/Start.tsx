import { ArrowLeft, ArrowRight, Check, Home, ListOrdered, RotateCcw } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Button } from "../components/Button";
import { CommandPalette, useSettingsCommands } from "../components/CommandPalette";
import { Logo } from "../components/Logo";
import { ThemeToggle } from "../components/ThemeToggle";
import { useToast } from "../components/Toast";
import type { Command } from "../lib/commands";
import { spring } from "../lib/motion";
import {
  allowedIndex, blockers, DEFAULT_STATE, firstBlocked, isOnboardState, STEPS, STORAGE_KEY, STORAGE_VERSION, stepIndex,
  type OnboardState,
} from "../lib/onboarding";
import type { SetupInput } from "../lib/snippet";
import { clearState, loadState, saveState } from "../lib/storage";
import { DoneStep, InitStep, InstallStep, LabelStep, StackStep, VerifyStep, type StepProps } from "../onboarding/steps";
import { SpanPreview } from "../onboarding/SpanPreview";
import "../onboarding/Onboarding.css";

const VIEWS: Record<(typeof STEPS)[number]["id"], (p: StepProps) => React.ReactElement> = {
  stack: StackStep, install: InstallStep, init: InitStep, label: LabelStep, verify: VerifyStep, done: DoneStep,
};

const LEDES: Record<(typeof STEPS)[number]["id"], string> = {
  stack: "Three questions decide the setup. Nothing leaves your browser.",
  install: "One package, from source.",
  init: "One hook in sentry_sdk.init. Change a setting and watch the code follow.",
  label: "One attribute per run, so par compares like with like.",
  verify: "Parline adds no UI of its own: everything is in your Sentry.",
  done: "Everything you chose, as one file.",
};

/** The step the hash names, or -1 when it names none (e.g. #ob-main from the skip link). */
const hashStep = () => stepIndex(window.location.hash.replace(/^#/, ""));

/** A step heading takes focus when it mounts after a move (not on first load). The new step
 * mounts only once the old one has finished leaving, so this focuses the right element. */
function StepTitle({ focus, children }: { focus: boolean; children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!focus) return;
    ref.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [focus]);
  return <h1 id="ob-step-title" ref={ref} tabIndex={-1} className="ob-step__title">{children}</h1>;
}

const slide = {
  enter: (dir: number) => ({ opacity: 0, x: dir * 48 }),
  center: { opacity: 1, x: 0 },
  exit: (dir: number) => ({ opacity: 0, x: dir * -48 }),
};

export function Start() {
  const toast = useToast();
  const [state, setState] = useState<OnboardState>(() => loadState(STORAGE_KEY, STORAGE_VERSION, isOnboardState) ?? DEFAULT_STATE);
  // A pasted #done with an unfinished setup lands on the first step that needs work.
  const [index, setIndex] = useState(() => allowedIndex(state, Math.max(0, hashStep())));
  const [dir, setDir] = useState(1);
  const [moved, setMoved] = useState(false);
  const latest = useRef(state);
  const shownIndex = useRef(index);

  const step = STEPS[index] ?? STEPS[0];
  const errors = blockers(state, step.id);
  const blocked = Object.keys(errors).length > 0;

  useEffect(() => {
    latest.current = state;
    saveState(STORAGE_KEY, STORAGE_VERSION, state);
  }, [state]);

  // The URL always names the step shown.
  useEffect(() => {
    shownIndex.current = index;
    const id = STEPS[index]?.id ?? STEPS[0].id;
    if (window.location.hash !== `#${id}`) window.history.replaceState(null, "", `#${id}`);
  }, [index]);

  useEffect(() => {
    const onHash = () => {
      const wanted = hashStep();
      if (wanted === -1) return; // not a step (e.g. an in-page anchor): stay put
      const next = allowedIndex(latest.current, wanted);
      if (next === shownIndex.current) return; // same step: nothing moves, focus stays put
      setIndex((cur) => {
        setDir(next >= cur ? 1 : -1);
        return next;
      });
      setMoved(true);
      setState((s) => (next > s.reached ? { ...s, reached: next } : s));
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const go = useCallback((target: number) => {
    if (target === index || target < 0 || target >= STEPS.length) return;
    const stop = firstBlocked(state);
    if (target > stop) {
      const at = STEPS[stop];
      toast.show(at ? `Finish "${at.title}" first` : "Fix the highlighted fields first", "error");
      if (stop !== index && at) window.location.hash = at.id;
      return;
    }
    window.location.hash = STEPS[target]?.id ?? "";
  }, [index, state, toast]);

  const update = useCallback((patch: Partial<OnboardState>) => setState((s) => ({ ...s, ...patch })), []);
  const setSetup = useCallback((patch: Partial<SetupInput>) => setState((s) => ({ ...s, setup: { ...s.setup, ...patch } })), []);
  const reset = useCallback(() => {
    clearState(STORAGE_KEY);
    setState(DEFAULT_STATE);
    window.location.hash = STEPS[0].id;
    toast.show("Started over");
  }, [toast]);

  // The ⌘K palette here: every step (through go(), so locked ones say what to finish first),
  // back to the overview, start over, and the shared settings.
  const settings = useSettingsCommands();
  const commands = useMemo<Command[]>(() => [
    ...STEPS.map((s, i) => ({
      id: `step-${s.id}`, group: "Go to", label: `Step ${i + 1}: ${s.title}`, hint: i === index ? "you are here" : undefined,
      keywords: ["step", s.id], icon: ListOrdered, run: () => go(i),
    })),
    { id: "overview", group: "Go to", label: "Back to the overview", hint: "/", keywords: ["home", "landing"], icon: Home, run: () => window.location.assign("/") },
    { id: "reset", group: "Do", label: "Start over", keywords: ["reset", "clear", "restart"], icon: RotateCcw, run: reset },
    ...settings,
  ], [index, go, reset, settings]);

  const View = VIEWS[step.id];
  const progress = index / (STEPS.length - 1);

  return (
    <div className="ob-page">
      <a className="skip-link" href="#ob-main" onClick={(e) => {
        e.preventDefault(); // the hash names the step; moving focus is all a skip link needs
        document.getElementById("ob-main")?.focus();
      }}>Skip to the step</a>
      <header className="ob-top">
        <div className="container ob-top__inner">
          <a href="/" className="nav__brand" aria-label="Parline, home"><Logo size={28} /></a>
          <span className="ob-top__title">Get started</span>
          <div className="ob-top__actions">
            <CommandPalette commands={commands} placeholder="Jump to a step, start over, switch the theme…" />
            <ThemeToggle />
            <Button href="/" variant="ghost" size="sm" icon={<ArrowLeft size={15} />}>Overview</Button>
          </div>
        </div>
      </header>

      <div className="container ob">
        <nav className="ob-rail" aria-label="Onboarding steps">
          <div className="ob-rail__track" aria-hidden="true">
            <m.span className="ob-rail__fill" initial={false} animate={{ scaleY: progress }} transition={spring.soft} />
          </div>
          <ol>
            {STEPS.map((s, i) => {
              const status = i < index ? "done" : i === index ? "current" : "todo";
              const reachable = i <= index || i <= Math.min(state.reached, firstBlocked(state));
              return (
                <li key={s.id}>
                  <button type="button" className={`ob-rail__step is-${status}`} onClick={() => go(i)} disabled={!reachable}
                    aria-current={i === index ? "step" : undefined}>
                    <span className="ob-rail__dot" aria-hidden="true">
                      {status === "done" ? <Check size={13} strokeWidth={3} /> : i + 1}
                    </span>
                    <span>{s.title}</span>
                    <span className="sr-only">{status === "done" ? " (done)" : status === "current" ? " (current)" : ""}</span>
                  </button>
                </li>
              );
            })}
          </ol>
          <Button variant="ghost" size="sm" icon={<RotateCcw size={14} />} onClick={reset}>Start over</Button>
        </nav>

        <main id="ob-main" className="ob-panel" tabIndex={-1}>
          <div className="ob-mprogress" aria-hidden="true">
            <span>Step {index + 1} of {STEPS.length}</span>
            <span className="ob-mprogress__bar"><m.i initial={false} animate={{ scaleX: (index + 1) / STEPS.length }} transition={spring.soft} /></span>
          </div>
          <AnimatePresence mode="wait" custom={dir} initial={false}>
            <m.section key={step.id} className="ob-step" custom={dir} variants={slide} initial="enter" animate="center" exit="exit"
              transition={{ duration: 0.32, ease: [0.16, 1, 0.3, 1] }} aria-labelledby="ob-step-title">
              <span className="eyebrow">Step {index + 1} of {STEPS.length}</span>
              <StepTitle focus={moved}>{index === 0 ? `Get started: ${step.title.toLowerCase()}` : step.title}</StepTitle>
              <p className="ob-step__lede">{LEDES[step.id]}</p>
              <View state={state} update={update} setSetup={setSetup} errors={errors} />
            </m.section>
          </AnimatePresence>

          <div className="ob-actions">
            <Button variant="ghost" icon={<ArrowLeft size={16} />} onClick={() => go(index - 1)} disabled={index === 0}>Back</Button>
            {blocked && <span className="ob-actions__why" role="status">Fix the highlighted fields to continue</span>}
            {index < STEPS.length - 1 ? (
              <Button variant="primary" iconRight={<ArrowRight size={16} />} onClick={() => go(index + 1)} disabled={blocked} magnetic>
                {index === STEPS.length - 2 ? "Finish" : `Next: ${STEPS[index + 1]?.title ?? ""}`}
              </Button>
            ) : (
              <Button href="/" variant="secondary" iconRight={<ArrowRight size={16} />}>Back to the overview</Button>
            )}
          </div>
        </main>
        <SpanPreview state={state} />
      </div>
    </div>
  );
}
