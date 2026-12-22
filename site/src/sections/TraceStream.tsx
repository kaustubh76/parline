import { Bot, Globe, MessageSquare, Pause, Play, RotateCcw, Wrench } from "lucide-react";
import { AnimatePresence, m, useInView, useReducedMotion } from "motion/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "../components/Button";
import { CauseTag, VerdictChip } from "../components/Chip";
import { Segmented } from "../components/Segmented";
import { SourceBadge } from "../components/SourceBadge";
import type { DataSource, DemoSpan, DemoTrace } from "../lib/data";
import type { Verdict } from "../lib/ledger";
import { money, ratioText } from "../lib/money";
import { spring } from "../lib/motion";
import { isHiddenFailure, ledgerParts, num, shortName, spanKind, str, traceRows, type SpanKind } from "../lib/trace";
import "./TraceStream.css";

type Phase = "waiting" | "streaming" | "stamping" | "done";
type View = "parline" | "sentry";

const STEP_MS = 230;
const STAMP_MS = 1300;

const ICON: Record<SpanKind, typeof Bot> = { agent: Bot, chat: MessageSquare, tool: Wrench, http: Globe, other: Globe };

function useTabVisible(): boolean {
  const [visible, setVisible] = useState(() => !document.hidden);
  useEffect(() => {
    const on = () => setVisible(!document.hidden);
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  return visible;
}

function StatusCell({ span, stamped }: { span: DemoSpan; stamped: boolean }) {
  const kind = spanKind(span.op);
  const code = num(span.attributes["http.response.status_code"]);
  if (kind === "http") {
    return <span className={`ts-status ts-status--${span.status === "ok" ? "ok" : "err"}`}>{code ?? span.status}</span>;
  }
  if (!stamped) {
    return <span className={`ts-status ts-status--${span.status === "ok" ? "ok" : "err"}`}>{span.status === "ok" ? "✓ ok" : span.status}</span>;
  }
  if (kind === "tool") {
    const outcome = str(span.attributes["parline.outcome"]) ?? "ok";
    const hidden = isHiddenFailure(span);
    return (
      <m.span className={`ts-stamp ${outcome === "ok" ? "ts-stamp--ok" : "ts-stamp--fail"}`} initial={{ scale: 0.3, opacity: 0, y: -6 }} animate={{ scale: 1, opacity: 1, y: 0 }} transition={spring.bouncy}>
        {outcome}
        {hidden && <span className="ts-hidden">hidden</span>}
      </m.span>
    );
  }
  if (kind === "chat") {
    const mid = num(span.attributes["parline.cost.mid"]);
    return (
      <m.span className="ts-stamp ts-stamp--cost tabular" initial={{ scale: 0.3, opacity: 0, y: -6 }} animate={{ scale: 1, opacity: 1, y: 0 }} transition={spring.bouncy}>
        {mid === null ? "unpriced" : money(mid)}
      </m.span>
    );
  }
  if (kind === "agent") {
    const verdict = str(span.attributes["parline.verdict"]) as Verdict | null;
    return verdict ? (
      <m.span initial={{ scale: 0.3, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ ...spring.bouncy, delay: 0.35 }}>
        <VerdictChip verdict={verdict} />
      </m.span>
    ) : null;
  }
  return null;
}

function LedgerStrip({ agent }: { agent: DemoSpan }) {
  const l = ledgerParts(agent);
  if (!l) return null;
  const a = agent.attributes;
  const ratio = num(a["parline.ratio"]);
  const provisional = a["parline.par.provisional"] === true;
  const n = num(a["parline.par.n"]);
  const dominant = str(a["parline.dominant"]);
  const scale = Math.max(l.actual, l.par);
  return (
    <m.div className="ts-ledger" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ ...spring.soft, delay: 0.5 }}>
      <div className="ts-ledger__head">
        <span>
          <strong className="tabular">{money(l.actual)}</strong> spent ·{" "}
          par <strong className="tabular">{money(l.par)}</strong>
          {provisional && <span className="muted"> (provisional, n={n ?? "?"})</span>}
        </span>
        {ratio !== null && <span className="ts-ratio tabular">{ratioText(ratio)} par</span>}
      </div>
      {l.stackable ? (
        <m.div
          className="ts-bar"
          role="img"
          aria-label={`Par ${money(l.par)}, then ${l.parts.map((p) => `${p.cause} ${money(p.usd)}`).join(", ")}: ${money(l.actual)} in all`}
          initial={{ clipPath: "inset(0 100% 0 0 round 8px)" }}
          animate={{ clipPath: "inset(0 0% 0 0 round 8px)" }}
          transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1], delay: 0.6 }}
        >
          <span className="ts-seg ts-seg--par" style={{ flexBasis: `${(l.par / scale) * 100}%` }}>par</span>
          {l.parts.map((p) => (
            <span key={p.cause} className={`ts-seg ts-seg--${p.cause}`} style={{ flexBasis: `${(p.usd / scale) * 100}%` }} title={`${p.cause} ${money(p.usd)}`} />
          ))}
        </m.div>
      ) : null}
      <ul className="ts-legend" aria-label="Over par, by cause">
        {l.parts.map((p) => (
          <li key={p.cause} className={dominant === p.cause ? "is-dominant" : ""}>
            <CauseTag cause={p.cause} />
            <span className="tabular">{money(p.usd)}</span>
            {dominant === p.cause && <span className="ts-dominant">dominant</span>}
          </li>
        ))}
      </ul>
    </m.div>
  );
}

function SentrySummary({ trace }: { trace: DemoTrace }) {
  const chats = trace.spans.filter((s) => s.op === "gen_ai.chat");
  const tools = trace.spans.filter((s) => s.op === "gen_ai.execute_tool");
  const tokens = chats.reduce((sum, s) => sum + (num(s.attributes["gen_ai.usage.total_tokens"]) ?? 0), 0);
  const hidden = tools.filter(isHiddenFailure).length;
  return (
    <m.div className="ts-ledger ts-ledger--sentry" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={spring.soft}>
      <div className="ts-ledger__head">
        <span>
          {chats.length} model calls · {tools.length} tool calls · <span className="tabular">{tokens.toLocaleString("en-US")}</span> tokens · every tool span{" "}
          <span className="ts-status ts-status--ok">✓ ok</span>
        </span>
      </div>
      <p className="ts-note">
        Nothing here says whether this run cost too much, or why. {hidden > 0 && <><strong>{hidden} of {tools.length}</strong> tool calls returned 404 Not Found, yet their spans say ok.</>}{" "}
        Switch to <strong>+ Parline</strong> to see what the hook adds.
      </p>
    </m.div>
  );
}

export function TraceStream({ trace, source }: { trace: DemoTrace; source: DataSource }) {
  const rows = useMemo(() => traceRows(trace), [trace]);
  const agent = rows[0]?.span;
  const total = Math.max(...trace.spans.map((s) => s.end_ms), 1);
  const reduced = useReducedMotion() ?? false;
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { amount: 0.25 });
  const visible = useTabVisible();
  const [arrived, setArrived] = useState(() => (reduced ? rows.length : 0));
  const [phase, setPhase] = useState<Phase>(() => (reduced ? "done" : "waiting"));
  const [paused, setPaused] = useState(false);
  const [view, setView] = useState<View>("parline");

  useEffect(() => {
    if (paused || !inView || !visible || phase === "done") return;
    let t: number;
    if (phase === "waiting") t = window.setTimeout(() => setPhase("streaming"), 500);
    else if (phase === "streaming")
      t = window.setTimeout(() => {
        if (arrived >= rows.length) setPhase("stamping");
        else setArrived((a) => a + 1);
      }, STEP_MS);
    else t = window.setTimeout(() => setPhase("done"), STAMP_MS);
    return () => window.clearTimeout(t);
  }, [phase, arrived, paused, inView, visible, rows.length]);

  const playing = phase !== "done";
  const stamped = view === "parline" && (phase === "stamping" || phase === "done");
  const topSpan = str(agent?.attributes["parline.top_span"]);
  const replay = () => {
    setArrived(reduced ? rows.length : 0);
    setPhase(reduced ? "done" : "waiting");
    setPaused(false);
  };

  return (
    <div className="ts" ref={ref}>
      <div className="ts__bar">
        <div className="ts__title">
          <span className="ts__live" data-on={playing && !paused ? "" : undefined} aria-hidden="true" />
          <span className="mono">trace · {trace.release}</span>
          <SourceBadge source={source} />
        </div>
        <div className="ts__controls">
          <Segmented size="sm" label="What the trace shows" value={view} onChange={setView}
            options={[{ value: "sentry", label: "Sentry alone" }, { value: "parline", label: "+ Parline" }]} />
          {playing ? (
            <Button size="sm" variant="ghost" icon={paused ? <Play size={14} /> : <Pause size={14} />} onClick={() => setPaused((p) => !p)} pressed={paused}>
              {paused ? "Resume" : "Pause"}
            </Button>
          ) : (
            <Button size="sm" variant="ghost" icon={<RotateCcw size={14} />} onClick={replay}>Replay</Button>
          )}
        </div>
      </div>
      {trace.question && <p className="ts__q"><span className="muted">user:</span> {trace.question}</p>}
      <ol className="ts__rows" aria-label="Spans of one agent run, in tree order">
        {rows.map((r) => {
          const shown = r.arrival < arrived || phase === "done";
          const kind = spanKind(r.span.op);
          const Icon = ICON[kind];
          const left = (r.span.start_ms / total) * 100;
          const width = Math.max(((r.span.end_ms - r.span.start_ms) / total) * 100, 0.8);
          const isTop = stamped && phase === "done" && r.span.span_id === topSpan;
          return (
            <m.li
              key={r.span.span_id}
              className={`ts-row ts-row--${kind}${isTop ? " is-top" : ""}`}
              aria-hidden={!shown}
              initial={false}
              animate={shown ? { opacity: 1, x: 0 } : { opacity: 0.14, x: 8 }}
              transition={spring.snappy}
            >
              <span className="ts-name" style={{ paddingLeft: `${r.depth * 18}px` }}>
                <Icon size={14} aria-hidden="true" className="ts-icon" />
                <span className="ts-label">{shortName(r.span)}</span>
                {isTop && <span className="ts-top">top span</span>}
              </span>
              <span className="ts-cell"><StatusCell span={r.span} stamped={stamped && kind !== "http"} /></span>
              <span className="ts-track" aria-hidden="true">
                <m.span className="ts-fill" style={{ left: `${left}%`, width: `${width}%` }} initial={false}
                  animate={{ scaleX: shown ? 1 : 0 }} transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }} />
              </span>
            </m.li>
          );
        })}
      </ol>
      <div className="ts__foot">
        <AnimatePresence mode="wait" initial={false}>
          {view === "sentry" && (phase === "done" || phase === "stamping") ? (
            <SentrySummary key="sentry" trace={trace} />
          ) : stamped && agent ? (
            <LedgerStrip key="ledger" agent={agent} />
          ) : (
            <m.p key="wait" className="ts-note" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
              Spans reach Sentry as they end, children first. Parline reads each one in <code>before_send_span</code>, then judges the run when its agent span arrives last.
            </m.p>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
