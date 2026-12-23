import { Ban, Check, CircleDashed, FastForward, LoaderCircle, Play, RotateCcw, Rocket, X } from "lucide-react";
import { m, useReducedMotion } from "motion/react";
import { useEffect, useEffectEvent, useState, type ReactNode } from "react";
import { Button } from "../components/Button";
import { CopyButton } from "../components/CopyButton";
import { Hint } from "../components/Hint";
import { Section } from "../components/Section";
import { Segmented } from "../components/Segmented";
import { SourceBadge } from "../components/SourceBadge";
import { Toggle } from "../components/Toggle";
import { COMMAND_EVENT } from "../lib/commands";
import { DEMO } from "../lib/data";
import "./Statement.css";

/*
 * Run it in CI. A pipeline you press play on: install, tests, then
 * `parline statement --fail-above 0.15`, whose output types out (the real CLI rendering)
 * and whose exit code is the real one for that pair of releases (site_data.py applies the
 * CLI's own rule and records it). A pricier release fails the gate, the run shakes, deploy
 * is blocked; turn the gate off and the same run ships.
 */

const LINE_MS = 45;

type Phase = "idle" | "install" | "tests" | "statement" | "verdict" | "done";
type StageState = "wait" | "run" | "ok" | "fail" | "blocked";

const AFTER: Record<Phase, number> = { idle: 0, install: 1, tests: 2, statement: 3, verdict: 4, done: 5 };

function StageIcon({ state }: { state: StageState }) {
  if (state === "run") return <LoaderCircle size={16} className="ci-spin" aria-hidden="true" />;
  if (state === "ok") return <Check size={16} aria-hidden="true" />;
  if (state === "fail") return <X size={16} aria-hidden="true" />;
  if (state === "blocked") return <Ban size={16} aria-hidden="true" />;
  return <CircleDashed size={16} aria-hidden="true" />;
}

const WORD: Record<StageState, string> = { wait: "waiting", run: "running", ok: "passed", fail: "failed", blocked: "blocked" };

function Stage({ name, state, children }: { name: string; state: StageState; children?: ReactNode }) {
  return (
    <li className={`ci-stage ci-stage--${state}`}>
      <span className="ci-stage__icon"><StageIcon state={state} /></span>
      <span className="ci-stage__name mono">{name}</span>
      {children}
      <span className="sr-only">: {WORD[state]}</span>
    </li>
  );
}

export function Statement() {
  const set = DEMO.statement_set;
  const pairs = set.statements.map((s) => ({
    value: `${s.from}→${s.to}`,
    label: `${s.from.split("@")[1] ?? s.from} → ${s.to.split("@")[1] ?? s.to}`,
    s,
  }));
  const [key, setKey] = useState(pairs[0]?.value ?? "");
  const current = pairs.find((p) => p.value === key)?.s ?? set.statements[0];
  const lines = current ? current.text.split("\n") : [];
  const reduced = useReducedMotion() ?? false;
  const [gateOn, setGateOn] = useState(true);
  const [phase, setPhase] = useState<Phase>("idle");
  const [shown, setShown] = useState(0);
  const [touched, setTouched] = useState(false);

  const exit = current && gateOn ? current.gate.exit : 0;
  const failed = exit !== 0;
  const at = AFTER[phase];

  useEffect(() => {
    let t: number | undefined;
    if (phase === "install") t = window.setTimeout(() => setPhase("tests"), 650);
    else if (phase === "tests") t = window.setTimeout(() => setPhase("statement"), 800);
    else if (phase === "statement") {
      t = shown < lines.length
        ? window.setTimeout(() => setShown((n) => n + 1), LINE_MS)
        : window.setTimeout(() => setPhase("verdict"), 260);
    } else if (phase === "verdict") t = window.setTimeout(() => setPhase("done"), 520);
    return () => window.clearTimeout(t);
  }, [phase, shown, lines.length]);

  const finish = () => {
    setShown(Number.MAX_SAFE_INTEGER);
    setPhase("done");
  };
  const run = () => {
    setTouched(true);
    if (reduced) {
      finish();
      return;
    }
    setShown(0);
    setPhase("install");
  };
  const reset = () => {
    setShown(0);
    setPhase("idle");
  };

  // "Run the CI gate" from the command palette: come into view and press play.
  const onCommand = useEffectEvent((e: Event) => {
    if ((e as CustomEvent<string>).detail !== "run-ci") return;
    document.getElementById("statement")?.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
    run();
  });
  useEffect(() => {
    window.addEventListener(COMMAND_EVENT, onCommand);
    return () => window.removeEventListener(COMMAND_EVENT, onCommand);
  }, []);
  const choose = (v: string) => {
    setKey(v);
    reset();
  };

  const command = current
    ? `parline statement --jsonl out/runs.jsonl --from ${current.from} --to ${current.to}${gateOn ? ` --fail-above ${current.gate.threshold}` : ""}`
    : "";
  const stage = (i: number, last = false): StageState => {
    if (at < i) return "wait";
    if (at === i) return "run";
    if (last) return failed ? "blocked" : "ok";
    return "ok";
  };
  const gateState: StageState = at < 3 ? "wait" : at === 3 ? "run" : failed ? "fail" : "ok";
  const deployState: StageState = at < 5 ? (at === 4 ? "run" : "wait") : failed ? "blocked" : "ok";
  const running = phase !== "idle" && phase !== "done";
  const typing = phase === "statement" && shown < lines.length;
  const showOutput = at >= 3;

  return (
    <Section
      id="statement"
      eyebrow="Release statement"
      title={<>Spend per <span className="gradient-text">successful</span> run, release to release.</>}
      lede="Runs, success, spend, spend per success with a 90% bootstrap interval, over-par excess, blind share and the shortfall per run, overall and per task. With --fail-above it exits 3, so a pricier release fails CI. Press run."
      aside={<SourceBadge source={set.source} />}
      tone="violet"
      edge="wave"
      hint={<Hint done={touched}>Run it in CI</Hint>}
    >
      <div className="ci">
        <div className="ci__controls">
          <Segmented scroll label="Releases compared" value={key} onChange={choose} options={pairs.map(({ value, label }) => ({ value, label }))} />
          <Toggle checked={gateOn} onChange={(on) => { setGateOn(on); reset(); }} label="Gate with --fail-above 0.15" />
          <div className="ci__actions">
            {running ? (
              <Button variant="secondary" icon={<FastForward size={16} />} onClick={finish}>Skip</Button>
            ) : phase === "done" ? (
              <Button variant="secondary" icon={<RotateCcw size={16} />} onClick={run}>Run again</Button>
            ) : (
              <Button variant="primary" icon={<Play size={16} />} onClick={run}>Run in CI</Button>
            )}
          </div>
        </div>

        <m.div
          className={`ci__board card screen${phase === "done" ? (failed ? " is-failed" : " is-passed") : ""}`}
          animate={phase === "done" && failed && !reduced ? { x: [0, -12, 12, -8, 8, -3, 0] } : { x: 0 }}
          transition={{ duration: 0.5 }}
        >
          <ol className="ci-pipe" aria-label="CI pipeline">
            <Stage name="pip install -e ." state={stage(1)} />
            <Stage name="pytest -q" state={stage(2)} />
            <Stage name="parline statement" state={gateState}>
              {at >= 4 && <span className={`ci-exit ci-exit--${failed ? "fail" : "ok"} tabular`}>exit {exit}</span>}
            </Stage>
            <Stage name="deploy" state={deployState}>
              {phase === "done" && !failed && <Rocket size={15} aria-hidden="true" className="ci-rocket" />}
            </Stage>
          </ol>

          <div className="stm__cmd">
            <code><span className="stm__prompt" aria-hidden="true">$</span> {command}</code>
            <CopyButton text={command} label="statement command" />
          </div>
          <pre className="stm__out" tabIndex={0} aria-label={`Statement ${current?.from ?? ""} to ${current?.to ?? ""}`}>
            {!showOutput ? (
              <span className="stm__idle">{phase === "idle" ? "Press “Run in CI”." : "…"}</span>
            ) : (
              <>
                <span aria-hidden={typing}>
                  {lines.slice(0, shown).join("\n")}
                  {typing && <span className="stm__cursor">▍</span>}
                </span>
                {typing && <span className="sr-only">{current?.text}</span>}
                {at >= 4 && (
                  <span className={`stm__exit${failed ? " is-fail" : ""}`}>
                    {"\n"}
                    {failed && current?.gate.stderr ? `${current.gate.stderr}\n` : ""}
                    {`exit ${exit}`}
                  </span>
                )}
              </>
            )}
          </pre>
          <p className="sr-only" aria-live="polite">
            {phase === "done" ? (failed ? `CI failed: parline statement exited ${exit}; deploy blocked.` : "CI passed: deployed.") : ""}
          </p>
        </m.div>
      </div>
    </Section>
  );
}
