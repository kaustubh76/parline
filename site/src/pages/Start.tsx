import { ArrowLeft, ArrowRight, Check, RotateCcw } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "../components/Button";
import { Logo } from "../components/Logo";
import { ThemeToggle } from "../components/ThemeToggle";
import { useToast } from "../components/Toast";
import { spring } from "../lib/motion";
import {
  blockers, DEFAULT_STATE, isOnboardState, STEPS, STORAGE_KEY, STORAGE_VERSION, stepIndex, type OnboardState,
} from "../lib/onboarding";
import type { SetupInput } from "../lib/snippet";
import { clearState, loadState, saveState } from "../lib/storage";
import { DoneStep, InitStep, InstallStep, LabelStep, StackStep, VerifyStep, type StepProps } from "../onboarding/steps";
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

const hashIndex = () => Math.max(0, stepIndex(window.location.hash.replace(/^#/, "")));

const slide = {
  enter: (dir: number) => ({ opacity: 0, x: dir * 48 }),
  center: { opacity: 1, x: 0 },
  exit: (dir: number) => ({ opacity: 0, x: dir * -48 }),
};

export function Start() {
  const toast = useToast();
  const [state, setState] = useState<OnboardState>(() => {
    const saved = loadState(STORAGE_KEY, STORAGE_VERSION, isOnboardState) ?? DEFAULT_STATE;
    return { ...saved, reached: Math.max(saved.reached, hashIndex()) };
  });
  const [index, setIndex] = useState(hashIndex);
  const [dir, setDir] = useState(1);
  const heading = useRef<HTMLHeadingElement>(null);
  const shown = useRef(index);

  const step = STEPS[index] ?? STEPS[0];
  const errors = blockers(state, step.id);
  const blocked = Object.keys(errors).length > 0;

  useEffect(() => {
    saveState(STORAGE_KEY, STORAGE_VERSION, state);
  }, [state]);

  useEffect(() => {
    if (!window.location.hash) window.history.replaceState(null, "", `#${STEPS[0].id}`);
    const onHash = () => {
      const next = hashIndex();
      setIndex((cur) => {
        setDir(next >= cur ? 1 : -1);
        return next;
      });
      setState((s) => (next > s.reached ? { ...s, reached: next } : s));
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // Move focus to the new step's heading (not on first load), as a page change would.
  // Compare with the last index shown, not a first-run flag: StrictMode runs effects twice.
  useEffect(() => {
    if (shown.current === index) return;
    shown.current = index;
    heading.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [index]);

  const go = useCallback((target: number) => {
    if (target === index || target < 0 || target >= STEPS.length) return;
    if (target > index && blocked) {
      toast.show("Fix the highlighted fields first", "error");
      return;
    }
    window.location.hash = STEPS[target]?.id ?? "";
  }, [index, blocked, toast]);

  const update = useCallback((patch: Partial<OnboardState>) => setState((s) => ({ ...s, ...patch })), []);
  const setSetup = useCallback((patch: Partial<SetupInput>) => setState((s) => ({ ...s, setup: { ...s.setup, ...patch } })), []);
  const reset = () => {
    clearState(STORAGE_KEY);
    setState(DEFAULT_STATE);
    window.location.hash = STEPS[0].id;
    toast.show("Started over");
  };

  const View = VIEWS[step.id];
  const progress = index / (STEPS.length - 1);

  return (
    <div className="ob-page">
      <a className="skip-link" href="#ob-main">Skip to the step</a>
      <header className="ob-top">
        <div className="container ob-top__inner">
          <a href="/" className="nav__brand" aria-label="Parline, home"><Logo size={28} /></a>
          <span className="ob-top__title">Get started</span>
          <div className="ob-top__actions">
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
              const reachable = i <= state.reached || i <= index;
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

        <main id="ob-main" className="ob-panel">
          <div className="ob-mprogress" aria-hidden="true">
            <span>Step {index + 1} of {STEPS.length}</span>
            <span className="ob-mprogress__bar"><m.i initial={false} animate={{ scaleX: (index + 1) / STEPS.length }} transition={spring.soft} /></span>
          </div>
          <AnimatePresence mode="wait" custom={dir} initial={false}>
            <m.section key={step.id} className="ob-step" custom={dir} variants={slide} initial="enter" animate="center" exit="exit"
              transition={{ duration: 0.32, ease: [0.16, 1, 0.3, 1] }} aria-labelledby="ob-step-title">
              <span className="eyebrow">Step {index + 1} of {STEPS.length}</span>
              {index === 0 ? (
                <h1 id="ob-step-title" ref={heading} tabIndex={-1} className="ob-step__title">Get started: {step.title.toLowerCase()}</h1>
              ) : (
                <h1 id="ob-step-title" ref={heading} tabIndex={-1} className="ob-step__title">{step.title}</h1>
              )}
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
      </div>
    </div>
  );
}
