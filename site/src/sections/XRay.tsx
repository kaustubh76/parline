import { Bot, Globe, MessageSquare, MoveHorizontal, Wrench } from "lucide-react";
import { animate, m, useInView, useMotionValue, useMotionValueEvent, useReducedMotion, useTransform } from "motion/react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { CauseTag, VerdictChip } from "../components/Chip";
import { Hint } from "../components/Hint";
import { Section } from "../components/Section";
import { SourceBadge } from "../components/SourceBadge";
import { DEMO, heroTrace, type DemoSpan, type DemoTrace } from "../lib/data";
import type { Verdict } from "../lib/ledger";
import { money, ratioText } from "../lib/money";
import { isHiddenFailure, ledgerParts, num, shortName, spanKind, str, traceRows, type SpanKind, type TraceRow } from "../lib/trace";
import { useTilt } from "../motion/useTilt";
import "./XRay.css";

/*
 * X-ray: one run of Repo Scout, drawn twice and stacked. Underneath, what Sentry stores
 * on its own: every tool span says ok. On top, clipped by a scanner you drag, what Parline
 * wrote on the same spans: the 404s it found, what each call cost, and the run's verdict.
 */

const ICON: Record<SpanKind, typeof Bot> = { agent: Bot, chat: MessageSquare, tool: Wrench, http: Globe, other: Globe };

const GAPS = [
  { big: "$0.00", title: "A price list, not a price", body: "Sentry prices a call by looking its model name up. Local, self-hosted, renamed and brand-new models don't match, so their cost reads zero." },
  { big: "?", title: "What it cost, never what it should have", body: "A run that loops three times and a clean run look alike on a cost chart. One bar is just taller, and nothing says why." },
  { big: "$ / ✓", title: "Nobody watches spend per success", body: "A release that makes each run cheaper but fails more often looks like a win on every cost chart. Regression issues watch latency, not this." },
];

function SentryCell({ span }: { span: DemoSpan }) {
  if (spanKind(span.op) === "http") {
    const code = num(span.attributes["http.response.status_code"]);
    return <span className={`xs xs--${span.status === "ok" ? "ok" : "err"}`}>{code ?? span.status}</span>;
  }
  return <span className={`xs xs--${span.status === "ok" ? "ok" : "err"}`}>{span.status === "ok" ? "✓ ok" : span.status}</span>;
}

function ParlineCell({ span }: { span: DemoSpan }) {
  const kind = spanKind(span.op);
  if (kind === "http") {
    const code = num(span.attributes["http.response.status_code"]);
    return <span className={`xs xs--${span.status === "ok" ? "ok" : "err"}`}>{code ?? span.status}</span>;
  }
  if (kind === "tool") {
    const outcome = str(span.attributes["parline.outcome"]) ?? "ok";
    return (
      <span className={`xp xp--${outcome === "ok" ? "ok" : "fail"}`}>
        {outcome}
        {isHiddenFailure(span) && <span className="xp__tag">hidden</span>}
      </span>
    );
  }
  if (kind === "chat") {
    const mid = num(span.attributes["parline.cost.mid"]);
    return <span className="xp xp--cost tabular">{mid === null ? "unpriced" : money(mid)}</span>;
  }
  if (kind === "agent") {
    const verdict = str(span.attributes["parline.verdict"]) as Verdict | null;
    return verdict ? <VerdictChip verdict={verdict} /> : null;
  }
  return null;
}

function SentryFoot({ trace }: { trace: DemoTrace }) {
  const chats = trace.spans.filter((s) => spanKind(s.op) === "chat");
  const tools = trace.spans.filter((s) => spanKind(s.op) === "tool");
  const tokens = chats.reduce((sum, s) => sum + (num(s.attributes["gen_ai.usage.total_tokens"]) ?? 0), 0);
  return (
    <div className="xfoot">
      <p className="xfoot__head">
        {chats.length} model calls · {tools.length} tool calls · <span className="tabular">{tokens.toLocaleString("en-US")}</span> tokens
      </p>
      <p className="xfoot__body">Every tool span: <span className="xs xs--ok">✓ ok</span>. Nothing here says whether this run cost too much, or why.</p>
    </div>
  );
}

function ParlineFoot({ agent }: { agent: DemoSpan }) {
  const l = ledgerParts(agent);
  if (!l) return null;
  const a = agent.attributes;
  const ratio = num(a["parline.ratio"]);
  const provisional = a["parline.par.provisional"] === true;
  const n = num(a["parline.par.n"]);
  const dominant = str(a["parline.dominant"]);
  const scale = Math.max(l.actual, l.par);
  return (
    <div className="xfoot">
      <p className="xfoot__head">
        <strong className="tabular">{money(l.actual)}</strong> spent · par <strong className="tabular">{money(l.par)}</strong>
        {provisional && <span className="xfoot__muted"> (provisional, n={n ?? "?"})</span>}
        {ratio !== null && <span className="xfoot__ratio tabular">{ratioText(ratio)} par</span>}
      </p>
      {l.stackable && (
        <div className="xbar" aria-hidden="true">
          <span className="xbar__seg xbar__seg--par" style={{ flexBasis: `${(l.par / scale) * 100}%` }}>par</span>
          {l.parts.map((p) => (
            <span key={p.cause} className={`xbar__seg xbar__seg--${p.cause}`} style={{ flexBasis: `${(p.usd / scale) * 100}%` }} />
          ))}
        </div>
      )}
      <ul className="xfoot__legend">
        {l.parts.map((p) => (
          <li key={p.cause}>
            <CauseTag cause={p.cause} /> <span className="tabular">{money(p.usd)}</span>
            {dominant === p.cause && <span className="xfoot__dom">dominant</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Layer({ kind, rows, total, trace, topSpan }: { kind: "sentry" | "parline"; rows: TraceRow[]; total: number; trace: DemoTrace; topSpan: string | null }) {
  const agent = rows[0]?.span;
  return (
    <div className={`xlayer xlayer--${kind}`} aria-hidden="true">
      <ol className="xrows">
        {rows.map((r) => {
          const k = spanKind(r.span.op);
          const Icon = ICON[k];
          const failed = kind === "parline" && k === "tool" && str(r.span.attributes["parline.outcome"]) !== "ok";
          const top = kind === "parline" && r.span.span_id === topSpan;
          return (
            <li key={r.span.span_id} className={`xrow xrow--${k}${failed ? " is-failed" : ""}${top ? " is-top" : ""}`}>
              <span className="xrow__name" style={{ paddingLeft: `${r.depth * 16}px` }}>
                <Icon size={14} className="xrow__icon" />
                <span className="xrow__label">{shortName(r.span)}</span>
                {top && <span className="xrow__top">top span</span>}
              </span>
              <span className="xrow__cell">{kind === "sentry" ? <SentryCell span={r.span} /> : <ParlineCell span={r.span} />}</span>
              <span className="xrow__track">
                <span
                  className="xrow__fill"
                  style={{ left: `${(r.span.start_ms / total) * 100}%`, width: `${Math.max(((r.span.end_ms - r.span.start_ms) / total) * 100, 0.8)}%` }}
                />
              </span>
            </li>
          );
        })}
      </ol>
      {kind === "sentry" ? <SentryFoot trace={trace} /> : agent ? <ParlineFoot agent={agent} /> : null}
    </div>
  );
}

function Gap({ big, title, body, tilt }: { big: string; title: string; body: string; tilt: number }) {
  const t = useTilt(5);
  return (
    <m.li className="xgap card paper" style={{ ...t.style, rotate: tilt }} onPointerMove={t.onPointerMove} onPointerLeave={t.onPointerLeave}>
      <span className="xgap__big" aria-hidden="true">{big}</span>
      <h3 className="xgap__title">{title}</h3>
      <p className="xgap__body">{body}</p>
    </m.li>
  );
}

export function XRay() {
  const trace = heroTrace();
  const rows = useMemo(() => traceRows(trace), [trace]);
  const total = Math.max(...trace.spans.map((s) => s.end_ms), 1);
  const agent = rows[0]?.span;
  const topSpan = str(agent?.attributes["parline.top_span"]);
  const tools = trace.spans.filter((s) => spanKind(s.op) === "tool");
  const hidden = tools.filter(isHiddenFailure).length;
  const l = agent ? ledgerParts(agent) : null;

  const reduced = useReducedMotion();
  const stageRef = useRef<HTMLDivElement>(null);
  const handleRef = useRef<HTMLDivElement>(null);
  const pos = useMotionValue(reduced ? 50 : 100);
  const [touched, setTouched] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [swept, setSwept] = useState(false);
  const inView = useInView(stageRef, { once: true, amount: 0.45 });

  const clip = useTransform(pos, (v) => `inset(0 0 0 ${v}%)`);
  const left = useTransform(pos, (v) => `${v}%`);
  const sentryLabel = useTransform(pos, [6, 16], [0, 1]);
  const parlineLabel = useTransform(pos, [84, 94], [1, 0]);

  // Keep the slider's ARIA value in step without re-rendering the two traces.
  useMotionValueEvent(pos, "change", (v) => {
    const el = handleRef.current;
    if (!el) return;
    const n = Math.round(v);
    el.setAttribute("aria-valuenow", String(n));
    el.setAttribute("aria-valuetext", `${n}%: left of the scanner is Sentry alone, right of it is what Parline adds`);
  });

  // One sweep the first time the trace is in view; grabbing the scanner cancels it.
  useEffect(() => {
    if (!inView || swept || reduced || touched) return;
    const sweep = animate(pos, [100, 7, 52], {
      duration: 2.8, times: [0, 0.5, 1], ease: "easeInOut", onComplete: () => setSwept(true),
    });
    return () => sweep.stop();
  }, [inView, swept, reduced, touched, pos]);

  const setFrom = (e: PointerEvent<HTMLElement>) => {
    const r = stageRef.current?.getBoundingClientRect();
    if (!r || r.width === 0) return;
    pos.set(Math.min(100, Math.max(0, ((e.clientX - r.left) / r.width) * 100)));
  };
  const onDown = (e: PointerEvent<HTMLElement>) => {
    // A finger only grabs the handle (so the page still scrolls); a mouse grabs anywhere.
    if (e.pointerType === "touch" && e.currentTarget === stageRef.current) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    pos.stop();
    setTouched(true);
    setDragging(true);
    setFrom(e);
  };
  const onMove = (e: PointerEvent<HTMLElement>) => {
    if (dragging) setFrom(e);
  };
  const onUp = () => setDragging(false);
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step: Record<string, number> = { ArrowLeft: -4, ArrowRight: 4, PageDown: -20, PageUp: 20 };
    let next: number | null = null;
    if (e.key in step) next = pos.get() + (step[e.key] ?? 0);
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = 100;
    if (next === null) return;
    e.preventDefault();
    pos.stop();
    setTouched(true);
    pos.set(Math.min(100, Math.max(0, next)));
  };

  const summary = `Sentry alone: ${trace.spans.length} spans, and every tool span's status is ok. With Parline: ${hidden} of ${tools.length} tool calls returned notfound behind an ok status; the run cost ${l ? money(l.actual) : "?"} against par ${l ? money(l.par) : "?"}${num(agent?.attributes["parline.ratio"]) ? `, ${ratioText(num(agent?.attributes["parline.ratio"]) ?? 0)} par` : ""}, mostly ${str(agent?.attributes["parline.dominant"]) ?? "?"}.`;

  return (
    <Section
      id="xray"
      eyebrow="X-ray"
      title={<>Sentry sees <span className="gradient-text">ok</span>. Parline sees a 404.</>}
      lede="One run of Repo Scout, the agent Parline is measured on, as Sentry stores it and as Parline judges it. Drag the scanner across the trace."
      tone="pink"
      edge="wave"
      hint={<Hint done={touched}>Drag the scanner</Hint>}
    >
      <div className="xray card screen">
        <div className="xray__bar">
          <span className="mono xray__trace">trace · {trace.release}</span>
          <SourceBadge source={DEMO.trace_set.source} />
        </div>
        {trace.question && <p className="xray__q"><span className="xray__muted">user:</span> {trace.question}</p>}
        <p className="sr-only">{summary}</p>
        <div
          ref={stageRef}
          className={`xray__stage${dragging ? " is-dragging" : ""}`}
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={onUp}
          onPointerCancel={onUp}
        >
          <Layer kind="sentry" rows={rows} total={total} trace={trace} topSpan={topSpan} />
          <m.div className="xray__over" style={{ clipPath: clip }}>
            <Layer kind="parline" rows={rows} total={total} trace={trace} topSpan={topSpan} />
          </m.div>
          <m.div className="xray__scan" style={{ left }}>
            <m.span className="xray__tag xray__tag--l" style={{ opacity: sentryLabel }} aria-hidden="true">Sentry alone</m.span>
            <m.span className="xray__tag xray__tag--r" style={{ opacity: parlineLabel }} aria-hidden="true">+ Parline</m.span>
            <div
              ref={handleRef}
              className="xray__handle"
              role="slider"
              tabIndex={0}
              aria-label="Scanner"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(pos.get())}
              aria-valuetext={`${Math.round(pos.get())}%: left of the scanner is Sentry alone, right of it is what Parline adds`}
              onKeyDown={onKey}
              onPointerDown={onDown}
              onPointerMove={onMove}
              onPointerUp={onUp}
              onPointerCancel={onUp}
            >
              <MoveHorizontal size={16} aria-hidden="true" />
            </div>
          </m.div>
        </div>
      </div>
      <ul className="xgaps" aria-label="What a cost chart alone leaves open">
        {GAPS.map((g, i) => <Gap key={g.title} {...g} tilt={[-1.5, 1, -0.5][i] ?? 0} />)}
      </ul>
    </Section>
  );
}
