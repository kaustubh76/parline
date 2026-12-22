import { Table2 } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { useId, useMemo, useState } from "react";
import { AnimatedNumber } from "../components/AnimatedNumber";
import { Button } from "../components/Button";
import { Card } from "../components/Card";
import { Hint } from "../components/Hint";
import { Section } from "../components/Section";
import { Segmented } from "../components/Segmented";
import { lanes, logTicks } from "../lib/beeswarm";
import { MARKET } from "../lib/data";
import { markCall, venueCost } from "../lib/market";
import { money } from "../lib/money";
import { spring } from "../lib/motion";
import "./MarketMarks.css";
import { TokenPad } from "./market/TokenPad";

const W = 1000;
const PAD = 28;
const LANE = 16;
const R = 6;

const shortModel = (id: string) => id.split("/")[1] ?? id;

function Slider({ label, value, min, max, step, onChange, unit }: {
  label: string; value: number; min: number; max: number; step: number; unit: string; onChange: (v: number) => void;
}) {
  const id = useId();
  return (
    <div className="mm-slider">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="range" min={min} max={max} step={step} value={value}
        onChange={(e) => onChange(Number(e.target.value))} aria-valuetext={`${value.toLocaleString("en-US")} ${unit}`}
        style={{ "--fill": `${((value - min) / (max - min)) * 100}%` } as React.CSSProperties} />
      <output htmlFor={id} className="tabular">{value.toLocaleString("en-US")} <span className="muted">{unit}</span></output>
    </div>
  );
}

export function MarketMarks() {
  const [modelId, setModelId] = useState(MARKET.demo_model);
  const [tin, setTin] = useState(900);
  const [tout, setTout] = useState(46);
  const [table, setTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);

  const model = MARKET.models.find((x) => x.id === modelId) ?? MARKET.models[0];
  const calc = useMemo(() => {
    if (!model) return null;
    const costs = model.venues.map((v) => venueCost(v, tin, tout));
    const mark = markCall(model.venues, tin, tout);
    const lo = Math.min(...costs);
    const hi = Math.max(...costs);
    const pad = 1.18;
    const x0 = Math.log10(lo / pad);
    const x1 = Math.log10(hi * pad);
    const x = (c: number) => PAD + ((Math.log10(c) - x0) / (x1 - x0)) * (W - 2 * PAD);
    const xs = costs.map(x);
    const ls = lanes(xs, R * 2 + 3);
    const laneCount = Math.max(...ls) + 1;
    return { costs, mark, lo, hi, x, xs, ls, laneCount, ticks: logTicks(lo / pad, hi * pad) };
  }, [model, tin, tout]);
  if (!model || !calc) return null;

  const plotH = calc.laneCount * LANE + 70;
  const baseY = 44;
  const spread = calc.hi / calc.lo;
  const hovered = hover === null ? null : model.venues[hover];
  const sorted = model.venues.map((v, i) => ({ v, cost: calc.costs[i] ?? 0 })).sort((a, b) => a.cost - b.cost);

  return (
    <Section
      id="market"
      eyebrow="Market marks"
      title={<>One model. {model.endpoints} prices.</>}
      lede={<>Open-weight models are sold by many hosts at very different prices. Parline prices every call three ways: at the <strong>market mid</strong> (the median host), at the <strong>best host</strong>, and at what you <strong>actually paid</strong>. The gap between paid and mid is the <em>provider</em> part of the ledger.</>}
      aside={<span className="mm-src mono">OpenRouter public prices · snapshot {MARKET.asof.slice(0, 10)}</span>}
      tone="orange"
      edge="zigzag"
      hint={<Hint done={tin !== 900 || tout !== 46}>Drag the puck: tokens in × tokens out</Hint>}
    >
      <Card className="mm screen" spotlight={false}>
        <div className="mm__controls">
          <Segmented size="sm" scroll label="Model" value={modelId} onChange={setModelId}
            options={MARKET.models.map((x) => ({ value: x.id, label: shortModel(x.id), hint: x.name }))} />
          <div className="mm__tokens">
            <TokenPad tin={tin} tout={tout} onChange={(a, b) => { setTin(a); setTout(b); }} />
            <div className="mm__sliders">
              <Slider label="Input tokens" value={tin} min={100} max={20000} step={100} unit="in" onChange={setTin} />
              <Slider label="Output tokens" value={tout} min={10} max={2000} step={2} unit="out" onChange={setTout} />
            </div>
          </div>
        </div>

        <div className="mm__stats">
          <div className="mm-stat"><span className="mm-stat__k">best host</span><AnimatedNumber className="mm-stat__v" value={calc.mark.best} format={money} /><span className="mm-stat__s">{calc.mark.bestHost}</span></div>
          <div className="mm-stat"><span className="mm-stat__k">market mid</span><AnimatedNumber className="mm-stat__v" value={calc.mark.mid} format={money} /><span className="mm-stat__s">median of {model.endpoints} endpoints</span></div>
          <div className="mm-stat"><span className="mm-stat__k">spread</span><AnimatedNumber className="mm-stat__v mm-stat__v--hot" value={spread} format={(v) => `${v.toFixed(1)}×`} /><span className="mm-stat__s">priciest ÷ cheapest, this call</span></div>
          <div className="mm-stat"><span className="mm-stat__k">hosts</span><span className="mm-stat__v tabular">{model.hosts}</span><span className="mm-stat__s">{model.endpoints} endpoints</span></div>
        </div>

        <div className="mm__plot">
          <svg viewBox={`0 0 ${W} ${plotH}`} role="img" aria-label={`Cost of one call of ${model.name} (${tin} input, ${tout} output tokens) at each of ${model.endpoints} endpoints: from ${money(calc.lo)} to ${money(calc.hi)}; market mid ${money(calc.mark.mid)}, best host ${calc.mark.bestHost} at ${money(calc.mark.best)}.`}>
            {calc.ticks.map((t) => (
              <g key={t} className="mm-tick">
                <line x1={calc.x(t)} x2={calc.x(t)} y1={baseY - 18} y2={plotH - 22} />
                <text x={calc.x(t)} y={plotH - 6} textAnchor="middle">{money(t)}</text>
              </g>
            ))}
            <g className="mm-ref mm-ref--mid">
              <line x1={calc.x(calc.mark.mid)} x2={calc.x(calc.mark.mid)} y1={baseY - 26} y2={plotH - 22} />
              <text x={calc.x(calc.mark.mid)} y={baseY - 30} textAnchor="middle">mid</text>
            </g>
            <g className="mm-ref mm-ref--best">
              <line x1={calc.x(calc.mark.best)} x2={calc.x(calc.mark.best)} y1={baseY - 26} y2={plotH - 22} />
              <text x={calc.x(calc.mark.best)} y={baseY - 30} textAnchor="start" dx={-4}>best</text>
            </g>
            {model.venues.map((v, i) => (
              <m.circle
                key={`${model.id}-${i}`}
                className={`mm-dot${v.provider === calc.mark.bestHost && (calc.costs[i] ?? 0) === calc.mark.best ? " is-best" : ""}${hover === i ? " is-hover" : ""}`}
                r={hover === i ? R + 2 : R}
                initial={{ cx: W / 2, cy: baseY, opacity: 0 }}
                animate={{ cx: calc.xs[i] ?? 0, cy: baseY + (calc.ls[i] ?? 0) * LANE, opacity: 1 }}
                transition={{ ...spring.soft, delay: Math.min(i * 0.012, 0.4) }}
                onPointerEnter={() => setHover(i)}
                onPointerLeave={() => setHover(null)}
                aria-hidden="true"
              />
            ))}
          </svg>
          <AnimatePresence>
            {hovered && hover !== null && (
              <m.div className="mm-tip" style={{ left: `${Math.min(Math.max(((calc.xs[hover] ?? 0) / W) * 100, 12), 88)}%`, top: `${((baseY + (calc.ls[hover] ?? 0) * LANE) / plotH) * 100}%` }}
                initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={spring.snappy}>
                <strong>{hovered.provider}</strong>
                <span className="tabular">{money(calc.costs[hover] ?? 0)} this call</span>
                <span className="muted">{hovered.quantization} · ${(hovered.p_in * 1e6).toFixed(3)}/M in</span>
              </m.div>
            )}
          </AnimatePresence>
        </div>

        <div className="mm__foot">
          <p className="muted">Each dot is one endpoint selling <code>{model.id}</code>, priced for this exact token mix. Hover a dot for the host.</p>
          <Button size="sm" variant="secondary" icon={<Table2 size={15} />} onClick={() => setTable((t) => !t)} pressed={table}>
            {table ? "Hide table" : "Show table"}
          </Button>
        </div>
        <AnimatePresence initial={false}>
          {table && (
            <m.div className="mm__table" initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={spring.soft}>
              <table>
                <caption className="sr-only">Cost of this call at each endpoint, cheapest first</caption>
                <thead><tr><th scope="col">Host</th><th scope="col">Quantization</th><th scope="col">$/M input</th><th scope="col">$/M output</th><th scope="col">This call</th></tr></thead>
                <tbody>
                  {sorted.map(({ v, cost }, i) => (
                    <tr key={`${v.provider}-${i}`}>
                      <td>{v.provider}</td><td className="mono">{v.quantization}</td>
                      <td className="tabular">{(v.p_in * 1e6).toFixed(3)}</td><td className="tabular">{(v.p_out * 1e6).toFixed(3)}</td>
                      <td className="tabular">{money(cost)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </m.div>
          )}
        </AnimatePresence>
      </Card>
    </Section>
  );
}
