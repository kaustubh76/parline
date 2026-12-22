import { Bot, Gauge, Layers } from "lucide-react";
import { m, useMotionValueEvent, useReducedMotion, useScroll, useTransform, type MotionValue } from "motion/react";
import { useRef, useState } from "react";
import { Band } from "../components/Band";
import { VerdictChip } from "../components/Chip";
import { heroTrace, type DemoSpan } from "../lib/data";
import type { Verdict } from "../lib/ledger";
import { money, ratioText } from "../lib/money";
import { fadeUp, reveal, stagger } from "../lib/motion";
import { demoIssue, isHiddenFailure, num, shortName, spanKind, str } from "../lib/trace";
import { useMedia } from "../lib/useMedia";
import "./SpanStory.css";

/*
 * Life of a span: how Parline works, told by one real span of the demo trace. On wide
 * screens it is a scroll story: the stage sticks (native scroll, nothing hijacked) and the
 * scroll position carries the span from your agent, through Parline, into Sentry, so it runs
 * backwards as well as forwards. Small screens and reduced motion get the three stops as
 * still frames. Every value shown is read off the demo trace.
 */

const STOPS = [
  {
    icon: Bot,
    station: "your agent · sentry_sdk",
    title: "Your agent emits spans",
    body: "Model calls, tool calls and the run itself, on Sentry's gen_ai conventions. Label each run with its task so par compares like with like.",
    code: '"parline.task": "release_lookup"',
  },
  {
    icon: Gauge,
    station: "Parline · before_send_span",
    title: "Parline judges the run",
    body: "Inside before_send_span: what each tool really returned, every call marked to market, par learned from clean runs only, the excess split into five causes.",
    code: "before_send_span=Parline()",
  },
  {
    icon: Layers,
    station: "Sentry · Explore and Issues",
    title: "Sentry holds the answer",
    body: "parline.* attributes on the spans for Explore, dashboards and alerts; Blind spend, Over par and Spend Regression issues; a release statement for CI.",
    code: "sum(tags[parline.over_par.usd,number])",
  },
] as const;

interface StoryData {
  tool: DemoSpan;
  http: DemoSpan | undefined;
  chips: [string, string][];
  verdict: Verdict | null;
  ratio: number | null;
  dominant: string | null;
  issue: ReturnType<typeof demoIssue>;
}

function storyData(): StoryData | null {
  const trace = heroTrace();
  const agent = trace.spans.find((s) => spanKind(s.op) === "agent");
  const tool = trace.spans.find(isHiddenFailure) ?? trace.spans.find((s) => spanKind(s.op) === "tool");
  if (!agent || !tool) return null;
  const http = trace.spans.find((s) => s.parent_span_id === tool.span_id && spanKind(s.op) === "http");
  const a = agent.attributes;
  const chips: [string, string][] = [];
  const outcome = str(tool.attributes["parline.outcome"]);
  if (outcome) chips.push(["parline.outcome", outcome]);
  if (tool.attributes["parline.failed"] === true) chips.push(["parline.failed", "true"]);
  const verdict = str(a["parline.verdict"]);
  if (verdict) chips.push(["parline.verdict", verdict]);
  const ratio = num(a["parline.ratio"]);
  if (ratio !== null) chips.push(["parline.ratio", ratioText(ratio)]);
  const over = num(a["parline.over_par.usd"]);
  if (over !== null) chips.push(["parline.over_par.usd", money(over)]);
  return {
    tool, http, chips, verdict: verdict as Verdict | null, ratio, dominant: str(a["parline.dominant"]),
    issue: demoIssue(agent, trace),
  };
}

const DATA = storyData();

function IssueNote({ d }: { d: StoryData }) {
  const i = d.issue;
  if (!i) return null;
  if (i.raised) {
    return (
      <div className="snote snote--issue">
        <span className="snote__k">Sentry issue</span>
        <span className="snote__title">{i.raised.title}</span>
      </div>
    );
  }
  return (
    <div className="snote">
      <span className="snote__k">Issues</span>
      <span>
        None for this run yet: par is provisional ({i.n ?? "?"} clean run{i.n === 1 ? "" : "s"}), and a provisional par never pages anyone.
        {i.withFirmPar && <> Once par is firm (5 clean runs), the same run would open: <q className="snote__title">{i.withFirmPar.title}</q></>}
      </span>
    </div>
  );
}

function ExploreRow({ d }: { d: StoryData }) {
  return (
    <div className="sexplore">
      <span className="sexplore__k">Explore · span.op:gen_ai.invoke_agent</span>
      <span className="sexplore__row">
        <span className="mono">invoke_agent repo-scout</span>
        {d.verdict && <VerdictChip verdict={d.verdict} />}
        {d.ratio !== null && <span className="tabular">{ratioText(d.ratio)}</span>}
        {d.dominant && <span className="sexplore__dom">{d.dominant}</span>}
      </span>
    </div>
  );
}

/** "✓ ok" crossfading into what the tool really returned, as the scroll reaches Parline. */
function FlipStatus({ flip, outcome }: { flip: MotionValue<number>; outcome: string }) {
  const ok = useTransform(flip, (v) => 1 - v);
  return (
    <>
      <m.span className="sstat sstat--ok" style={{ opacity: ok }}>✓ ok</m.span>
      <m.span className="sstat sstat--fail" style={{ opacity: flip }}>{outcome}</m.span>
    </>
  );
}

/** The span card. `judged` and `chipsShown` are either fixed (still frames) or driven by scroll. */
function SpanCard({ d, judged, chipsShown }: { d: StoryData; judged: boolean | MotionValue<number>; chipsShown: number | MotionValue<number> }) {
  const flip = typeof judged === "boolean" ? null : judged;
  const code = num(d.http?.attributes["http.response.status_code"]);
  return (
    <div className="sspan">
      <div className="sspan__head">
        <span className="mono sspan__name">{shortName(d.tool)}</span>
        <span className="sspan__status">
          {flip ? (
            <FlipStatus flip={flip} outcome={str(d.tool.attributes["parline.outcome"]) ?? "?"} />
          ) : judged ? (
            <span className="sstat sstat--fail">{str(d.tool.attributes["parline.outcome"]) ?? "?"}</span>
          ) : (
            <span className="sstat sstat--ok">✓ ok</span>
          )}
        </span>
      </div>
      {d.http && (
        <p className="sspan__child mono">
          {shortName(d.http)} → <span className="sspan__code">{code ?? d.http.status}</span>
        </p>
      )}
      <ul className="schips" aria-label="Attributes Parline adds">
        {typeof chipsShown === "number"
          ? chipsShown === 0 && <li className="schips__empty">no parline.* attributes yet</li>
          : <ChipsEmpty progress={chipsShown} />}
        {d.chips.map(([k, v], i) =>
          typeof chipsShown === "number" ? (
            i < chipsShown ? <li key={k} className="schip"><code>{k}</code> <b>{v}</b></li> : null
          ) : (
            <ScrollChip key={k} k={k} v={v} index={i} progress={chipsShown} />
          ),
        )}
      </ul>
    </div>
  );
}

/** Before Parline has seen the span there is nothing of its own on it: say so, then make room. */
function ChipsEmpty({ progress }: { progress: MotionValue<number> }) {
  const opacity = useTransform(progress, [0, 0.5], [1, 0]);
  return <m.li className="schips__empty" style={{ opacity }} aria-hidden="true">no parline.* attributes yet</m.li>;
}

function ScrollChip({ k, v, index, progress }: { k: string; v: string; index: number; progress: MotionValue<number> }) {
  const opacity = useTransform(progress, [index, index + 0.8], [0, 1]);
  const y = useTransform(progress, [index, index + 0.8], [-34, 0]);
  const rotate = useTransform(progress, [index, index + 0.8], [index % 2 ? 8 : -8, 0]);
  return <m.li className="schip" style={{ opacity, y, rotate }}><code>{k}</code> <b>{v}</b></m.li>;
}

function StoryScroll({ d }: { d: StoryData }) {
  const track = useRef<HTMLDivElement>(null);
  const { scrollYProgress: p } = useScroll({ target: track, offset: ["start start", "end end"] });
  const [step, setStep] = useState(0);
  useMotionValueEvent(p, "change", (v) => setStep(v < 0.3 ? 0 : v < 0.7 ? 1 : 2));

  const railX = useTransform(p, [0, 0.14, 0.3, 0.6, 0.74, 1], ["0%", "0%", "33.333%", "33.333%", "66.667%", "66.667%"]);
  // The card fades in at the agent, and fades out as it lands in Sentry (as the Explore row).
  const cardIn = useTransform(p, [0, 0.05, 0.74, 0.8], [0.4, 1, 1, 0]);
  const judged = useTransform(p, [0.36, 0.4], [0, 1]);
  const chips = useTransform(p, [0.38, 0.58], [0, d.chips.length]);
  const sentryIn = useTransform(p, [0.76, 0.84], [0, 1]);
  const sentryY = useTransform(p, [0.76, 0.84], [24, 0]);
  const fill = useTransform(p, [0, 1], [0, 1]);

  return (
    <div ref={track} className="story__track">
      <div className="story__sticky">
        <div className="container story__stage">
          <ol className="story__stations" aria-hidden="true">
            {STOPS.map((s, i) => (
              <li key={s.station} className={`sstation${step === i ? " is-active" : ""}`}>
                <s.icon size={18} />
                <span>{s.station}</span>
              </li>
            ))}
          </ol>
          <div className="story__lane" aria-hidden="true">
            <m.span className="story__progress" style={{ scaleX: fill }} />
            <m.div className="story__rail" style={{ x: railX }}>
              <m.div className="story__card" style={{ opacity: cardIn }}>
                <SpanCard d={d} judged={judged} chipsShown={chips} />
              </m.div>
            </m.div>
            <m.div className="story__sentry" style={{ opacity: sentryIn, y: sentryY }}>
              <ExploreRow d={d} />
              <IssueNote d={d} />
            </m.div>
          </div>
          <ol className="story__steps">
            {STOPS.map((s, i) => (
              <li key={s.title} className={`sstep${step === i ? " is-active" : ""}`} aria-current={step === i ? "step" : undefined}>
                <span className="sstep__n mono">0{i + 1}</span>
                <h3 className="sstep__title">{s.title}</h3>
                <p className="sstep__body">{s.body}</p>
                <code className="sstep__code">{s.code}</code>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </div>
  );
}

function StoryFrames({ d }: { d: StoryData }) {
  return (
    <m.ol className="container story__frames" variants={stagger(0.12)} {...reveal}>
      {STOPS.map((s, i) => (
        <m.li key={s.title} className="sframe card" variants={fadeUp}>
          <span className="sstation is-active"><s.icon size={18} aria-hidden="true" /> <span>{s.station}</span></span>
          <h3 className="sstep__title">{s.title}</h3>
          <p className="sstep__body">{s.body}</p>
          <code className="sstep__code">{s.code}</code>
          <div className="sframe__art screen">
            {i < 2 ? <SpanCard d={d} judged={i === 1} chipsShown={i === 1 ? d.chips.length : 0} /> : <><ExploreRow d={d} /><IssueNote d={d} /></>}
          </div>
        </m.li>
      ))}
    </m.ol>
  );
}

export function SpanStory() {
  const reduced = useReducedMotion();
  const wide = useMedia("(min-width: 900px)");
  return (
    <Band tone="ink" edge="zigzag" id="how" className="story" aria-labelledby="how-title">
      <m.header className="container story__head" variants={stagger(0.08)} {...reveal}>
        <m.span className="eyebrow" variants={fadeUp}>How it works</m.span>
        <m.h2 id="how-title" className="section__title" variants={fadeUp}>
          One line in <code className="story__code">sentry_sdk.init</code>. <span className="gradient-text">Three stops.</span>
        </m.h2>
        <m.p className="story__lede" variants={fadeUp}>
          No server, no database, no extra service, no LLM judge. Every number can be recomputed from the spans and a
          dated price snapshot. Scroll, and follow one span of the demo run.
        </m.p>
      </m.header>
      {DATA && (wide && !reduced ? <StoryScroll d={DATA} /> : <StoryFrames d={DATA} />)}
    </Band>
  );
}
