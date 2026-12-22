import { CircleCheck, EyeOff, Maximize2, MessageSquare, Repeat, RotateCcw, Server, Share2, Shuffle, Wrench, type LucideIcon } from "lucide-react";
import { m } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import { Hint } from "../components/Hint";
import { Section } from "../components/Section";
import { Toggle } from "../components/Toggle";
import { useToast } from "../components/Toast";
import { UsdInput } from "../components/UsdInput";
import { copyText } from "../lib/clipboard";
import { money } from "../lib/money";
import { spring } from "../lib/motion";
import {
  DEFAULT_PRESET, evaluate, isPlayState, MAX_STEPS, newId, PRESETS, presetState, type PlayState, type PlayStep,
} from "../lib/playground";
import { decodeState, encodeState, readHashParam } from "../lib/shareState";
import { Readout } from "./playground/Readout";
import { StepList } from "./playground/StepList";
import { Waterfall } from "./playground/Waterfall";
import "./Playground.css";

const VERDICT_WORDS: Record<string, string> = {
  on_par: "on par", over_par: "over par", far_over_par: "far over par", blind: "blind spend",
  no_par_yet: "no par yet", unpriced: "unpriced",
};

/** Each example run as a tile: an icon and a colour, so the six read apart at a glance. */
const TILE: Record<string, { icon: LucideIcon; tone: string }> = {
  "appendix-a": { icon: Shuffle, tone: "pink" },
  clean: { icon: CircleCheck, tone: "mint" },
  "retry-storm": { icon: Repeat, tone: "orange" },
  "pricier-host": { icon: Server, tone: "violet" },
  blind: { icon: EyeOff, tone: "paper" },
  "fewer-turns": { icon: Maximize2, tone: "pink" },
};

function fromHash(): PlayState | null {
  if (typeof window === "undefined") return null;
  const enc = readHashParam(window.location.hash, "run");
  return enc ? decodeState(enc, isPlayState) : null;
}

export function Playground() {
  const toast = useToast();
  const [state, setState] = useState<PlayState>(() => fromHash() ?? presetState(DEFAULT_PRESET));
  const [preset, setPreset] = useState<string | null>(() => (fromHash() ? null : DEFAULT_PRESET));
  const evaluation = useMemo(() => evaluate(state), [state]);
  const [touched, setTouched] = useState(false);

  useEffect(() => {
    if (fromHash()) document.getElementById("playground")?.scrollIntoView();
    else if (readHashParam(window.location.hash, "run")) toast.show("That run link couldn't be read: showing the worked example", "error");
  }, [toast]);

  // A run sent here while the page is open (the hero's "Open in the playground", or a pasted
  // link): load it and come into view.
  useEffect(() => {
    const onHash = () => {
      const next = fromHash();
      if (!next) return;
      setState(next);
      setPreset(null);
      document.getElementById("playground")?.scrollIntoView({ behavior: "smooth", block: "start" });
      toast.show("Run loaded into the playground", "success");
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [toast]);

  const edit = (next: PlayState) => {
    setState(next);
    setPreset(null);
    setTouched(true);
  };
  const choose = (id: string) => {
    setState(presetState(id));
    setPreset(id);
    setTouched(true);
  };
  const add = (kind: "chat" | "tool") => {
    if (state.steps.length >= MAX_STEPS) return;
    const step: PlayStep = kind === "chat"
      ? { id: newId("c"), kind: "chat", mid: 0.001, paid: null }
      : { id: newId("t"), kind: "tool", name: "search_repos", outcome: "ok" };
    edit({ ...state, steps: [...state.steps, step] });
  };
  const share = async () => {
    const url = `${window.location.origin}${window.location.pathname}#run=${encodeState(state)}`;
    window.history.replaceState(null, "", url);
    const ok = await copyText(url);
    toast.show(ok ? "Link to this run copied" : "Couldn't copy: the link is in the address bar", ok ? "success" : "info");
  };

  const { ledger, verdict } = evaluation;
  const summary = `Verdict ${VERDICT_WORDS[verdict] ?? verdict}. ${ledger.ratio ? `${ledger.ratio.toFixed(2)} times par.` : ""} ${
    ledger.over_par !== null ? `Over par ${money(ledger.over_par)}.` : ""}${ledger.dominant !== "none" ? ` Dominant cause ${ledger.dominant}.` : ""}`;
  const current = PRESETS.find((p) => p.id === preset);

  return (
    <Section
      id="playground"
      eyebrow="Ledger playground"
      title={<>Where did the money <span className="gradient-text">above par</span> go?</>}
      lede="Pick a run, then break it: reorder steps, fail a tool, change par. Waste, detour, bloat and provider always add up to exactly actual − par. This is Parline's own ledger, checked against the Python on 300+ runs."
      tone="yellow"
      edge="zigzag"
      hint={<Hint done={touched}>Pick a run, then break it</Hint>}
    >
      <div className="pg-presets" role="group" aria-label="Example runs">
        {PRESETS.map((p) => {
          const tile = TILE[p.id] ?? { icon: Shuffle, tone: "paper" };
          const on = preset === p.id;
          return (
            <m.button
              key={p.id}
              type="button"
              className={`pg-tile pg-tile--${tile.tone}${on ? " is-on" : ""}`}
              aria-pressed={on}
              onClick={() => choose(p.id)}
              whileTap={{ scale: 0.96 }}
              transition={spring.snappy}
            >
              <span className="pg-tile__icon" aria-hidden="true"><tile.icon size={18} /></span>
              <span className="pg-tile__label">{p.label}</span>
            </m.button>
          );
        })}
      </div>
      <m.p key={preset ?? "custom"} className="pg-preset-hint muted" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} transition={spring.snappy}>
        {current ? current.hint : "Your own run. Share it with the button on the right."}
      </m.p>

      <div className="pg">
        <Card className="pg-build" spotlight={false}>
          <div className="pg-build__head">
            <h3 className="pg-h">The run</h3>
            <span className="muted pg-count">{state.steps.length} steps · {ledger.priced_calls} model calls</span>
          </div>
          <StepList
            steps={state.steps}
            waste={evaluation.waste}
            topSpan={ledger.top_span}
            onReorder={(steps) => edit({ ...state, steps })}
            onChange={(s) => edit({ ...state, steps: state.steps.map((x) => (x.id === s.id ? s : x)) })}
            onRemove={(id) => edit({ ...state, steps: state.steps.filter((x) => x.id !== id) })}
          />
          <div className="pg-add">
            <Button size="sm" variant="secondary" icon={<MessageSquare size={14} />} onClick={() => add("chat")} disabled={state.steps.length >= MAX_STEPS}>Add model call</Button>
            <Button size="sm" variant="secondary" icon={<Wrench size={14} />} onClick={() => add("tool")} disabled={state.steps.length >= MAX_STEPS}>Add tool call</Button>
          </div>
          <div className="pg-par">
            <h3 className="pg-h">Par for repo-scout / release_lookup</h3>
            <div className="pg-par__row">
              <UsdInput label="Par cost" value={state.parCost} onChange={(parCost) => edit({ ...state, parCost })} />
              <UsdInput label="Par model calls" plain value={state.parCalls} step={0.5} min={0} max={20} onChange={(parCalls) => edit({ ...state, parCalls })} />
            </div>
            <Toggle checked={state.provisional} onChange={(provisional) => edit({ ...state, provisional })}
              label="Par is provisional" description="Fewer than 5 clean runs behind it: reported, never used to raise issues." />
            <Toggle checked={state.broken} onChange={(broken) => edit({ ...state, broken })}
              label="Path broken" description="e.g. it answered without data: the whole run is blind spend." />
          </div>
        </Card>

        <Card className="pg-out screen" spotlight={false}>
          {/* a shockwave each time the verdict or the money over par changes */}
          <span key={`${verdict}:${ledger.over_par ?? "none"}`} className={`pg-burst pg-burst--${ledger.dominant}`} aria-hidden="true" />
          <div className="pg-out__head">
            <h3 className="pg-h">The ledger</h3>
            <div className="pg-out__actions">
              <Button size="sm" variant="ghost" icon={<RotateCcw size={14} />} onClick={() => choose(DEFAULT_PRESET)}>Reset</Button>
              <Button size="sm" variant="secondary" icon={<Share2 size={14} />} onClick={() => void share()}>Share this run</Button>
            </div>
          </div>
          {ledger.cost_actual === null ? (
            <p className="pg-quiet">No priced model call: Parline writes no numbers at all rather than invent a cost.</p>
          ) : (
            <Waterfall ledger={ledger} broken={state.broken} />
          )}
          <Readout evaluation={evaluation} state={state} />
          <p className="sr-only" aria-live="polite">{summary}</p>
        </Card>
      </div>
    </Section>
  );
}
