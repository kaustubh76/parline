import { Bomb, Check, ChevronDown, FileWarning, HardDrive, Radio, Repeat2, ShieldCheck, Waves, X, type LucideIcon } from "lucide-react";
import { AnimatePresence, m, useReducedMotion } from "motion/react";
import { useState } from "react";
import { Hint } from "../components/Hint";
import { Section } from "../components/Section";
import { spring } from "../lib/motion";
import "./Guarantees.css";

/*
 * Try to break it. Each button replays what one named test in the repository asserts about
 * the hook under that failure; the test is cited under the replay. Nothing runs here: these
 * are the tested outcomes, shown step by step.
 */

interface Chaos {
  id: string;
  icon: LucideIcon;
  button: string;
  attack: string;
  steps: string[];
  outcome: string;
  test: string;
}

const CHAOS: Chaos[] = [
  {
    id: "throw", icon: Bomb, button: "Throw inside the hook",
    attack: "Parline's par lookup raises RuntimeError('boom') on every run",
    steps: ["a clean run arrives, three times over", "the error is caught inside the hook", "it is logged once, not three times"],
    outcome: "the span leaves exactly as it arrived",
    test: "tests/integration/test_hook_more.py::test_internal_failure_leaves_the_span_exactly_as_it_arrived",
  },
  {
    id: "garbage", icon: FileWarning, button: "Feed it garbage",
    attack: "five malformed spans: no attributes, None attributes, no trace id, a NUL in a tool result",
    steps: ["each goes through before_send_span", "nothing raises"],
    outcome: "each one comes back as the very same object",
    test: "tests/integration/test_hook.py::test_never_raises_on_malformed_spans",
  },
  {
    id: "flood", icon: Waves, button: "Flood it with traces",
    attack: "500 traces whose agent span never arrives (orphan children only)",
    steps: ["every orphan opens a buffer", "buffers are capped at max_traces (50 in the test, 2,000 by default)"],
    outcome: "memory stays bounded",
    test: "tests/integration/test_hook.py::test_memory_is_bounded",
  },
  {
    id: "reenter", icon: Repeat2, button: "Open an issue from inside the hook",
    attack: "a failing run makes Parline call capture_event from inside before_send_span",
    steps: ["the capture runs while the hook is still working", "no lock is held across it, nothing loops"],
    outcome: "no deadlock: the run finishes (checked within 10 s)",
    test: "tests/integration/test_hook.py::test_issue_capture_inside_hook_does_not_recurse",
  },
  {
    id: "readonly", icon: HardDrive, button: "Make the disk read-only",
    attack: "saving par and regression state raises OSError: Read-only file system",
    steps: ["the save fails, and a warning is logged", "the run is judged anyway"],
    outcome: "the agent span still carries its parline.* attributes",
    test: "tests/integration/test_hook.py::test_agent_span_is_still_annotated_when_state_cannot_be_saved",
  },
  {
    id: "live", icon: Radio, button: "Fetch prices live, mid-run",
    attack: "a live OpenRouter price fetch fires during a traced run",
    steps: ["it runs on a worker thread, in an isolated scope", "the HTTP call is made directly, not through the SDK's instrumentation"],
    outcome: "no stray span reaches Sentry",
    test: "tests/integration/test_hook_more.py::test_live_price_fetch_during_a_run_leaks_no_spans",
  },
];

const LIMITS = [
  ["Model tokens only", "Tool fees, search APIs and GPU time are not priced; cached-input discounts are not applied. The market is OpenRouter's host list."],
  ["Par needs a task label", "Mixed tasks under one label give a meaningless par."],
  ["Sub-agents are their own runs", "A sub-agent has its own par and ledger and is one step of its parent's path; its cost is not added to the parent's ledger."],
  ["State is per process", "A run split across processes is judged on this process's spans."],
  ["Outcome rules are rules", "Tool outcome classification is rule-based; a domain-specific 'empty' needs a custom classifier."],
  ["It observes, it doesn't stop", "Parline reports what a run cost and why. It does not cut a run short."],
];

const STEP = 0.42;

function ChaosReplay({ c }: { c: Chaos }) {
  const reduced = useReducedMotion();
  const d = (i: number) => (reduced ? 0 : 0.25 + i * STEP);
  const lines = [c.attack, ...c.steps];
  return (
    <m.div key={c.id} className="chaos__console" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.15 }}>
      <div className="chaos__track" aria-hidden="true">
        <m.span className="chaos__span" initial={{ x: "-40%", rotate: 0 }}
          animate={reduced ? { x: "0%" } : { x: ["-40%", "0%", "0%", "0%", "0%"], rotate: [0, 0, -9, 9, 0] }}
          transition={{ duration: reduced ? 0 : 1.1, times: [0, 0.35, 0.55, 0.75, 1] }}>span</m.span>
        <span className="chaos__hook mono">before_send_span</span>
        <m.span className="chaos__boom" initial={{ scale: 0, opacity: 0 }} animate={reduced ? { opacity: 0 } : { scale: [0, 1.6, 0], opacity: [0, 1, 0] }}
          transition={{ duration: 0.6, delay: 0.45 }}><Bomb size={18} /></m.span>
      </div>
      <ol className="chaos__lines">
        {lines.map((l, i) => (
          <m.li key={l} className={i === 0 ? "is-attack" : ""} initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ ...spring.snappy, delay: d(i) }}>
            {i === 0 ? <X size={14} aria-hidden="true" /> : <span className="chaos__dot" aria-hidden="true" />} {l}
          </m.li>
        ))}
        <m.li className="is-outcome" initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} transition={{ ...spring.bouncy, delay: d(lines.length) }}>
          <Check size={15} aria-hidden="true" /> {c.outcome}
        </m.li>
      </ol>
      <p className="chaos__test">
        <ShieldCheck size={14} aria-hidden="true" /> proved by <code>{c.test}</code>
        <span className="chaos__note"> · a replay of what the test asserts, not a live run</span>
      </p>
    </m.div>
  );
}

export function Guarantees() {
  const [pick, setPick] = useState<string>(CHAOS[0]?.id ?? "");
  const [touched, setTouched] = useState(false);
  const current = CHAOS.find((c) => c.id === pick) ?? CHAOS[0];
  return (
    <Section
      id="guarantees"
      eyebrow="Engineering"
      title={<>Safe to put in production. <span className="gradient-text">Try to break it.</span></>}
      lede="A hook runs inside your app on every span. Pick a way to break it and watch what the tests prove happens. Below: the things it deliberately doesn't do."
      edge="wave"
      hint={<Hint done={touched}>Pick a way to break it</Hint>}
    >
      <div className="chaos">
        <div className="chaos__buttons" role="group" aria-label="Ways to break the hook">
          {CHAOS.map((c) => (
            <m.button key={c.id} type="button" className={`chaos__btn${pick === c.id ? " is-on" : ""}`} aria-pressed={pick === c.id}
              onClick={() => { setPick(c.id); setTouched(true); }} whileTap={{ scale: 0.95 }} transition={spring.snappy}>
              <c.icon size={18} aria-hidden="true" /> {c.button}
            </m.button>
          ))}
        </div>
        <div className="chaos__screen card screen" aria-live="polite">
          <AnimatePresence mode="wait" initial={false}>
            {current && <ChaosReplay key={current.id} c={current} />}
          </AnimatePresence>
        </div>
      </div>
      <div className="lim">
        <h3 className="lim__h">Limits, stated plainly</h3>
        {LIMITS.map(([title, body]) => (
          <details key={title} className="lim__item">
            <summary>
              <span>{title}</span>
              <ChevronDown size={16} aria-hidden="true" className="lim__chev" />
            </summary>
            <p className="muted">{body}</p>
          </details>
        ))}
      </div>
    </Section>
  );
}
