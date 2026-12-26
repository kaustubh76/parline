import { ExternalLink, MoveVertical, RotateCcw, X } from "lucide-react";
import { animate, AnimatePresence, m, useMotionValue, useReducedMotion, useTransform, type AnimationPlaybackControls, type MotionValue } from "motion/react";
import { memo, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";
import { AnimatedNumber } from "../../components/AnimatedNumber";
import { Button } from "../../components/Button";
import { CauseTag, VerdictChip } from "../../components/Chip";
import { Hint } from "../../components/Hint";
import { SourceBadge } from "../../components/SourceBadge";
import { evaluateField, FIELD, RUN_KIND_LABEL, summarize, toPlayState, type FieldRow } from "../../lib/field";
import { COMPONENTS, type Step } from "../../lib/ledger";
import { money, type Component } from "../../lib/money";
import { spring } from "../../lib/motion";
import { sendToPlayground } from "../../lib/runLink";
import { useMedia } from "../../lib/useMedia";
import "./ParField.css";

/*
 * Drag the par line. The field's runs (the collection's real runs, or generated ones before
 * it exists: FIELD.source says which) stand as bars, sorted by what they cost; the line is
 * par. Everything above it is re-judged on every move by Parline's own ledger (lib/field.ts,
 * proven equal to the Python): the part over par splits into its causes, a broken run turns
 * failure-pink top to bottom, and the counters roll. A ghost line keeps the honest par: the
 * median of the clean runs, as ParBook computed it.
 */

const W = 1000;
const H = 420;
const MEDIAN = FIELD.par.cost;
const BASE_ROWS = evaluateField(MEDIAN);
/** Run indices by what each run cost (independent of par): a skyline the par line crosses. */
const REAL = FIELD.source.kind === "real";
const FIELD_DETAIL = REAL
  ? `${FIELD.runs.length} real runs from environment "${FIELD.source.environment}", each as its spans recorded it. Every ledger, verdict and issue is re-computed by Parline's own code, and par is that collection's own par book.`
  : `${FIELD.runs.length} generated runs (tools/site_data.py). Each ledger, verdict and issue is computed by Parline's own code, and par is a ParBook over the clean runs. The runs are not measurements.`;
const ORDER = [...BASE_ROWS].sort((a, b) => a.actual - b.actual || a.run.index - b.run.index).map((r) => r.run.index);
const Y_MAX = Math.max(...BASE_ROWS.map((r) => r.actual)) * 1.08;
const P_MIN = MEDIAN * 0.35;
const P_MAX = Math.min(MEDIAN * 2.4, Y_MAX * 0.94);
const STEP = MEDIAN * 0.02;
const yOf = (usd: number) => H - (usd / Y_MAX) * H;
const usdAt = (yv: number) => ((H - yv) / H) * Y_MAX;
const clampPar = (p: number) => Math.min(P_MAX, Math.max(P_MIN, p));
const pctTop = (usd: number) => `${(yOf(usd) / H) * 100}%`;

const CAUSE_WORD: Record<Component, string> = {
  failure: "failure", waste: "waste", detour: "detour", bloat: "bloat", provider: "provider",
};

/** "model call 4, after get_latest_release → ratelimit": the costliest call in words. */
function describeTop(steps: readonly Step[], spanId: string): string | null {
  const at = steps.findIndex((s) => s.span_id === spanId);
  if (at < 0) return null;
  const call = steps.slice(0, at + 1).filter((s) => s.kind === "chat").length;
  const prev = [...steps.slice(0, at)].reverse().find((s) => s.kind !== "chat");
  return prev ? `model call ${call}, after ${prev.name} → ${prev.outcome}` : `model call ${call}`;
}

function signedParts(row: FieldRow): string {
  return COMPONENTS.map((c) => [c, row.ledger.components[c] ?? 0] as const)
    .filter(([, v]) => Math.abs(v) > 1e-9)
    .map(([c, v]) => `${CAUSE_WORD[c]} ${money(v)}`)
    .join(" · ");
}

/** Segments stacked upward from the par line: each one's top and height, in plot units. */
function stack(segments: readonly { cause: Component; value: number }[], parY: number) {
  const out: { cause: Component; y: number; h: number }[] = [];
  let top = parY;
  for (const s of segments) {
    const h = (s.value / Y_MAX) * H;
    top -= h;
    out.push({ cause: s.cause, y: top, h });
  }
  return out;
}

interface BarProps {
  row: FieldRow;
  slot: number;
  pos: number;
  par: number;
  state: "idle" | "focus" | "dim";
  pointerX: MotionValue<number>;
  ripple: boolean;
  hatch: string;
}

const Bar = memo(function Bar({ row, slot, pos, par, state, pointerX, ripple, hatch }: BarProps) {
  const cx = (pos + 0.5) * slot;
  // Bars near the pointer rise a little, a ripple that follows the cursor (no re-render).
  const lift = useTransform(pointerX, (px) => {
    if (!ripple) return 0;
    const d = Math.abs(px - cx);
    return d > 80 ? 0 : -10 * Math.exp(-(d * d) / (2 * 28 * 28));
  });
  const bw = Math.max(1.5, slot * 0.68);
  const x = cx - bw / 2;
  const top = yOf(row.actual);
  if (row.run.broken) {
    return (
      <m.g className={`bar bar--${state} bar--blind`} style={{ y: lift }}>
        <rect className="bar__seg bar__seg--failure bar__pop" x={x} y={top} width={bw} height={H - top} />
      </m.g>
    );
  }
  const parY = yOf(par);
  const baseTop = Math.max(top, parY);
  const segs = stack(row.segments, parY).map((s) => (
    <rect key={s.cause} className={`bar__seg bar__seg--${s.cause}`} x={x} y={s.y} width={bw} height={s.h} />
  ));
  return (
    <m.g className={`bar bar--${state}`} style={{ y: lift }}>
      <rect className="bar__base" x={x} y={baseTop} width={bw} height={H - baseTop} />
      {row.excess > 0 && (
        <g className="bar__pop">
          {segs}
          {row.mixed && <rect x={x} y={top} width={bw} height={parY - top} fill={`url(#${hatch})`} />}
        </g>
      )}
    </m.g>
  );
});

export function ParField() {
  const reduced = useReducedMotion();
  const narrow = useMedia("(max-width: 640px)");
  const fine = useMedia("(pointer: fine)");
  const hatch = `hatch-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const [par, setPar] = useState(MEDIAN);
  const [touched, setTouched] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [inspect, setInspect] = useState<number | null>(null);
  const [pinned, setPinned] = useState<number | null>(null);
  const [announce, setAnnounce] = useState("");
  const plotRef = useRef<HTMLDivElement>(null);
  const pointerX = useMotionValue(-1e4);
  const anim = useRef<AnimationPlaybackControls | null>(null);

  const rows = useMemo(() => evaluateField(par), [par]);
  const summary = useMemo(() => summarize(rows), [rows]);
  const shown = useMemo(() => {
    const all = ORDER.map((i) => rows[i]).filter((r): r is FieldRow => r !== undefined);
    return narrow ? all.filter((_, k) => k % 2 === 1) : all;
  }, [rows, narrow]);
  const slot = W / shown.length;

  // Positions shift when the layout switches between 120 and 60 bars: start fresh
  // (adjusted during render, React's pattern for state that follows a changed input).
  const [layout, setLayout] = useState(narrow);
  if (layout !== narrow) {
    setLayout(narrow);
    setInspect(null);
    setPinned(null);
  }

  const over = summary.overPar + summary.farOverPar;
  const offMedian = Math.abs(par - MEDIAN) / MEDIAN > 0.005;

  useEffect(() => {
    const t = window.setTimeout(() => {
      setAnnounce(`Par ${money(par)}. ${over} of ${summary.runs} runs over par, ${summary.blind} blind, ${money(summary.excess)} held above par, ${summary.issues} would open a Sentry issue.`);
    }, 450);
    return () => window.clearTimeout(t);
  }, [par, over, summary]);

  const setParSmooth = (target: number) => {
    anim.current?.stop();
    const to = clampPar(target);
    if (reduced) {
      setPar(to);
      return;
    }
    anim.current = animate(par, to, { ...spring.snappy, onUpdate: setPar });
  };

  // ---------------------------------------------------------------- dragging the line
  const parFromPointer = (e: PointerEvent<HTMLElement>) => {
    const r = plotRef.current?.getBoundingClientRect();
    if (!r || r.height === 0) return par;
    return clampPar(usdAt(((e.clientY - r.top) / r.height) * H));
  };
  const onLineDown = (e: PointerEvent<HTMLElement>) => {
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    anim.current?.stop();
    setDragging(true);
    setTouched(true);
    setPar(parFromPointer(e));
  };
  const onLineMove = (e: PointerEvent<HTMLElement>) => {
    if (dragging) setPar(parFromPointer(e));
  };
  const onLineUp = () => setDragging(false);

  const onSliderKey = (e: KeyboardEvent<HTMLElement>) => {
    const moves: Record<string, number> = {
      ArrowUp: STEP, ArrowRight: STEP, ArrowDown: -STEP, ArrowLeft: -STEP, PageUp: STEP * 5, PageDown: -STEP * 5,
    };
    let target: number | null = null;
    if (e.key in moves) target = par + (moves[e.key] ?? 0);
    else if (e.key === "Home") target = P_MIN;
    else if (e.key === "End") target = P_MAX;
    if (target === null) return;
    e.preventDefault();
    e.stopPropagation(); // the handle sits inside the plot: its keys must not also inspect runs
    setTouched(true);
    setParSmooth(target);
  };

  // ---------------------------------------------------------------- inspecting runs
  const posAt = (clientX: number) => {
    const r = plotRef.current?.getBoundingClientRect();
    if (!r || r.width === 0) return null;
    const xv = ((clientX - r.left) / r.width) * W;
    return { xv, pos: Math.min(shown.length - 1, Math.max(0, Math.floor(xv / slot))) };
  };
  const onPlotMove = (e: PointerEvent<HTMLDivElement>) => {
    if (e.pointerType !== "mouse" || dragging) return;
    const p = posAt(e.clientX);
    if (!p) return;
    pointerX.set(p.xv);
    setInspect(p.pos);
  };
  const onPlotLeave = () => {
    pointerX.set(-1e4);
    if (pinned === null) setInspect(null);
  };
  const onPlotClick = (e: MouseEvent<HTMLDivElement>) => {
    const p = posAt(e.clientX);
    if (!p) return;
    setInspect(p.pos);
    setPinned((cur) => (cur === p.pos ? null : p.pos));
  };
  const onPlotKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.target !== e.currentTarget) return; // keys meant for the par handle, not the plot
    const last = shown.length - 1;
    const cur = inspect ?? -1;
    let next: number | null = null;
    if (e.key === "ArrowRight") next = Math.min(last, cur + 1);
    else if (e.key === "ArrowLeft") next = Math.max(0, cur < 0 ? last : cur - 1);
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = last;
    else if ((e.key === "Enter" || e.key === " ") && inspect !== null) {
      e.preventDefault();
      setPinned((p) => (p === inspect ? null : inspect));
      return;
    } else if (e.key === "Escape") {
      setPinned(null);
      setInspect(null);
      return;
    }
    if (next === null) return;
    e.preventDefault();
    setInspect(next);
    if (pinned !== null) setPinned(next);
  };

  const focusRow = inspect !== null ? shown[inspect] : undefined;
  const pinnedRow = pinned !== null ? shown[pinned] : undefined;

  const openInPlayground = (row: FieldRow) => {
    const state = toPlayState(row.run, par);
    if (state) sendToPlayground(state);
  };

  // The positive causes' share of the excess, for the stacked strip; negatives listed apart.
  const positives = COMPONENTS.filter((c) => summary.byCause[c] > 1e-9);
  const negatives = COMPONENTS.filter((c) => summary.byCause[c] < -1e-9);
  const posTotal = positives.reduce((a, c) => a + summary.byCause[c], 0);

  return (
    <div className="parfield">
      <div className="parfield__stats" aria-hidden="true">
        <div className="pstat pstat--over">
          <AnimatedNumber value={over} format={(n) => String(Math.round(n))} className="pstat__n" />
          <span className="pstat__label">over par</span>
        </div>
        <div className="pstat pstat--blind">
          <AnimatedNumber value={summary.blind} format={(n) => String(Math.round(n))} className="pstat__n" />
          <span className="pstat__label">blind spend</span>
        </div>
        <div className="pstat pstat--usd">
          <AnimatedNumber value={summary.excess} format={money} className="pstat__n" />
          <span className="pstat__label">held above par</span>
        </div>
        <div className="pstat pstat--issues">
          <AnimatedNumber value={summary.issues} format={(n) => String(Math.round(n))} className="pstat__n" />
          <span className="pstat__label">Sentry issues</span>
        </div>
      </div>

      <div className="parfield__causes">
        <div className="causestrip" aria-hidden="true">
          {positives.map((c) => (
            <m.span key={c} layout transition={spring.snappy} className={`causestrip__seg causestrip__seg--${c}`} style={{ flexGrow: summary.byCause[c] / (posTotal || 1) }} />
          ))}
        </div>
        <ul className="causelist" aria-label="Held above par, by cause">
          {positives.map((c) => (
            <li key={c}><CauseTag cause={c}>{CAUSE_WORD[c]} <b className="tabular">{money(summary.byCause[c])}</b></CauseTag></li>
          ))}
          {negatives.map((c) => (
            <li key={c} className="causelist__neg" title="Negative: these runs' calls cost less than par per call">
              <CauseTag cause={c}>{CAUSE_WORD[c]} <b className="tabular">{money(summary.byCause[c])}</b></CauseTag>
            </li>
          ))}
        </ul>
      </div>

      <div
        ref={plotRef}
        className={`parfield__plot${dragging ? " is-dragging" : ""}`}
        role="group"
        tabIndex={0}
        aria-label={`${FIELD.runs.length} ${REAL ? "real" : "synthetic"} runs as bars, sorted by cost${narrow ? " (every other run shown)" : ""}. Left and right arrows inspect a run, Enter opens it.`}
        onPointerMove={onPlotMove}
        onPointerLeave={onPlotLeave}
        onClick={onPlotClick}
        onKeyDown={onPlotKey}
      >
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true" className="parfield__svg">
          <defs>
            <pattern id={hatch} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="7" stroke="rgb(255 255 255 / 0.55)" strokeWidth="2.2" />
            </pattern>
          </defs>
          <rect className="parfield__band" x="0" width={W} y={yOf(FIELD.par.hi)} height={yOf(FIELD.par.lo) - yOf(FIELD.par.hi)} />
          {shown.map((row, pos) => (
            <Bar
              key={row.run.index}
              row={row}
              pos={pos}
              slot={slot}
              par={par}
              hatch={hatch}
              pointerX={pointerX}
              ripple={fine && !reduced && !dragging}
              state={inspect === null ? "idle" : inspect === pos ? "focus" : "dim"}
            />
          ))}
          <line className="parfield__median" x1="0" x2={W} y1={yOf(MEDIAN)} y2={yOf(MEDIAN)} vectorEffect="non-scaling-stroke" />
          <line className="parfield__line" x1="0" x2={W} y1={yOf(par)} y2={yOf(par)} vectorEffect="non-scaling-stroke" />
        </svg>

        {offMedian && (
          <span className="parfield__median-label" style={{ top: pctTop(MEDIAN) }}>median of {FIELD.par.n} clean runs</span>
        )}

        {/* The grab zone around the line (pointer only) and the handle (also the keyboard slider). */}
        <div
          className="parfield__grab"
          style={{ top: pctTop(par) }}
          onPointerDown={onLineDown}
          onPointerMove={onLineMove}
          onPointerUp={onLineUp}
          onPointerCancel={onLineUp}
          onClick={(e) => e.stopPropagation()}
        >
          <div
            className="parfield__handle"
            role="slider"
            tabIndex={0}
            aria-label="Par"
            aria-valuemin={Number(P_MIN.toPrecision(4))}
            aria-valuemax={Number(P_MAX.toPrecision(4))}
            aria-valuenow={Number(par.toPrecision(4))}
            aria-valuetext={`par ${money(par)}, ${(par / MEDIAN).toFixed(2)} times the median of clean runs: ${over} of ${summary.runs} runs over par`}
            onKeyDown={onSliderKey}
          >
            <MoveVertical size={15} aria-hidden="true" />
            <span className="parfield__handle-k">par</span>
            <span className="parfield__handle-v tabular">{money(par)}</span>
          </div>
        </div>

        <AnimatePresence>
          {focusRow && inspect !== null && pinned === null && (
            <m.div
              key="tip"
              className={`parfield__tip${inspect / shown.length > 0.62 ? " is-left" : ""}`}
              style={{ left: `${((inspect + 0.5) / shown.length) * 100}%`, top: pctTop(focusRow.actual) }}
              initial={{ opacity: 0, scale: 0.92 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.92, transition: { duration: 0.1 } }}
              transition={spring.snappy}
              aria-hidden="true"
            >
              <span className="parfield__tip-head">Run {focusRow.run.index + 1} · {RUN_KIND_LABEL[focusRow.run.kind]}</span>
              <span className="tabular">{money(focusRow.actual)}{focusRow.ledger.ratio ? ` · ${focusRow.ledger.ratio.toFixed(2)}× par` : ""}</span>
              <VerdictChip verdict={focusRow.verdict} />
            </m.div>
          )}
        </AnimatePresence>
      </div>

      <div className="sr-only" aria-live="polite">{announce}</div>
      <div className="sr-only" aria-live="polite">
        {focusRow ? `Run ${focusRow.run.index + 1}, ${RUN_KIND_LABEL[focusRow.run.kind]}: ${money(focusRow.actual)}, verdict ${focusRow.verdict.replace(/_/g, " ")}.` : ""}
      </div>

      <AnimatePresence initial={false}>
        {pinnedRow && (
          <m.div
            key={pinnedRow.run.index}
            className="runcard paper"
            initial={{ opacity: 0, y: -8, height: 0 }}
            animate={{ opacity: 1, y: 0, height: "auto" }}
            exit={{ opacity: 0, y: -8, height: 0 }}
            transition={spring.snappy}
          >
            <div className="runcard__inner">
              <div className="runcard__head">
                <strong>Run {pinnedRow.run.index + 1} · {RUN_KIND_LABEL[pinnedRow.run.kind]}</strong>
                <VerdictChip verdict={pinnedRow.verdict} />
                <button type="button" className="runcard__close" aria-label="Close run" onClick={() => setPinned(null)}>
                  <X size={16} aria-hidden="true" />
                </button>
              </div>
              <p className="runcard__line tabular">
                Cost {money(pinnedRow.actual)} against par {money(par)}
                {pinnedRow.ledger.ratio ? ` (${pinnedRow.ledger.ratio.toFixed(2)}×)` : ""}.{" "}
                {pinnedRow.run.broken ? "The path broke, so every cent counts as failure." : pinnedRow.excess > 0 ? `${money(pinnedRow.excess)} above par: ${signedParts(pinnedRow)}.` : "Under the line: nothing held against it."}
              </p>
              {(() => {
                const top = describeTop(pinnedRow.run.steps, pinnedRow.ledger.top_span);
                return top ? <p className="runcard__line">Costliest call: {top}.</p> : null;
              })()}
              {pinnedRow.issue && (
                <p className="runcard__issue">
                  <span className="runcard__issue-k">Sentry issue</span> {pinnedRow.issue.title}
                </p>
              )}
              <div className="runcard__actions">
                <Button variant="primary" size="sm" iconRight={<ExternalLink size={14} />} onClick={() => openInPlayground(pinnedRow)}>
                  Open in the playground
                </Button>
              </div>
            </div>
          </m.div>
        )}
      </AnimatePresence>

      <div className="parfield__foot">
        <Hint done={touched}>Drag the par line</Hint>
        {offMedian && (
          <Button variant="secondary" size="sm" icon={<RotateCcw size={14} />} onClick={() => setParSmooth(MEDIAN)}>
            Snap to median
          </Button>
        )}
        <span className="parfield__parnote">
          Par = median of {FIELD.par.n} clean runs, 90% interval {money(FIELD.par.lo)}–{money(FIELD.par.hi)}
        </span>
        <SourceBadge source={FIELD.source} detail={FIELD_DETAIL} />
      </div>
    </div>
  );
}
