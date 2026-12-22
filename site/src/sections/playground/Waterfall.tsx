import { m } from "motion/react";
import { useId } from "react";
import { COMPONENTS, type Ledger } from "../../lib/ledger";
import { money } from "../../lib/money";
import { spring } from "../../lib/motion";
import { waterfall, type WaterfallBar } from "../../lib/playground";
import { useMedia } from "../../lib/useMedia";

const signed = (b: WaterfallBar) =>
  b.kind === "up" ? `+${money(b.value)}` : b.kind === "down" ? money(b.value) : b.kind === "muted" ? "not used" : money(b.value);

/** Par, each cause stacked on the running total (negative ones step down), then actual. */
export function Waterfall({ ledger, broken }: { ledger: Ledger; broken: boolean }) {
  const bars = waterfall(ledger, broken);
  const horizontal = useMedia("(max-width: 640px)");
  const pid = useId().replace(/[^A-Za-z0-9_-]/g, "");
  if (!bars) return null;

  const lo = Math.min(0, ...bars.flatMap((b) => [b.from, b.to]));
  const hi = Math.max(...bars.flatMap((b) => [b.from, b.to]), 1e-9);
  const n = bars.length;

  // Geometry: one band per bar along the band axis, value along the other.
  const W = horizontal ? 360 : 640;
  const H = horizontal ? n * 40 + 10 : 300;
  const padV = horizontal ? { a: 74, b: 70 } : { a: 34, b: 44 }; // value axis padding (start, end)
  const valueLen = (horizontal ? W : H) - padV.a - padV.b;
  const band = horizontal ? (H - 10) / n : (W - 20) / n;
  const thick = band * (horizontal ? 0.62 : 0.56);
  const pos = (v: number) => ((v - lo) / (hi - lo)) * valueLen;
  const rect = (b: WaterfallBar, i: number) => {
    const v0 = pos(Math.min(b.from, b.to));
    const v1 = pos(Math.max(b.from, b.to));
    const len = Math.max(v1 - v0, b.kind === "zero" || b.kind === "muted" ? 2 : 3);
    const c = (horizontal ? 5 : 10) + band * i + (band - thick) / 2;
    return horizontal
      ? { x: padV.a + v0, y: c, width: len, height: thick }
      : { x: c, y: H - padV.b - v0 - len, width: thick, height: len };
  };

  return (
    <svg className={`wf${horizontal ? " wf--h" : ""}`} viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label={`Waterfall: ${bars.map((b) => `${b.label} ${signed(b)}`).join(", ")}`}>
      <defs>
        {/* one hatch per cause: currentColor inside <defs> would resolve against the svg, not the bar */}
        {COMPONENTS.map((c) => (
          <pattern key={c} id={`${pid}-hatch-${c}`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="6" height="6" fill="var(--surface)" />
            <rect width="3" height="6" fill={`var(--c-${c})`} />
          </pattern>
        ))}
        <pattern id={`${pid}-par`} width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(135)">
          <rect width="8" height="8" fill="var(--surface-3)" />
          <rect width="3" height="8" fill="var(--line-strong)" />
        </pattern>
        <linearGradient id={`${pid}-actual`} x1="0" y1="0" x2={horizontal ? "1" : "0"} y2={horizontal ? "0" : "1"}>
          <stop offset="0" stopColor="#7c5cff" />
          <stop offset="1" stopColor="#e9479b" />
        </linearGradient>
      </defs>
      {/* zero line */}
      {horizontal ? (
        <line className="wf-axis" x1={padV.a + pos(0)} x2={padV.a + pos(0)} y1={0} y2={H} />
      ) : (
        <line className="wf-axis" x1={0} x2={W} y1={H - padV.b - pos(0)} y2={H - padV.b - pos(0)} />
      )}
      {bars.map((b, i) => {
        const r = rect(b, i);
        const next = bars[i + 1];
        const fill =
          b.key === "actual" ? `url(#${pid}-actual)` :
          b.key === "par" ? (b.kind === "muted" ? "none" : `url(#${pid}-par)`) :
          b.kind === "down" ? `url(#${pid}-hatch-${b.key})` : `var(--c-${b.key})`;
        const end = pos(b.to);
        const labelAt = horizontal
          ? { x: r.x + r.width + 6, y: r.y + r.height / 2 + 4, anchor: "start" as const }
          : { x: r.x + r.width / 2, y: r.y - 7, anchor: "middle" as const };
        return (
          <g key={b.key} className={`wf-bar wf-bar--${b.kind}`} style={b.key !== "par" && b.key !== "actual" ? { color: `var(--c-${b.key})` } : undefined}>
            <m.rect rx={4} initial={false} animate={r} transition={spring.soft} fill={fill}
              stroke={b.kind === "down" || b.kind === "muted" ? "currentColor" : "none"}
              strokeDasharray={b.kind === "muted" ? "4 4" : undefined} strokeWidth={b.kind === "muted" ? 1.5 : 1.5} />
            {next && next.key !== "actual" && (
              horizontal ? (
                <m.line className="wf-link" initial={false} animate={{ x1: padV.a + end, x2: padV.a + end, y1: r.y + r.height, y2: r.y + band }} transition={spring.soft} />
              ) : (
                <m.line className="wf-link" initial={false} animate={{ x1: r.x + r.width, x2: r.x + band, y1: H - padV.b - end, y2: H - padV.b - end }} transition={spring.soft} />
              )
            )}
            <m.text className="wf-value tabular" textAnchor={labelAt.anchor} initial={false} animate={{ x: labelAt.x, y: labelAt.y }} transition={spring.soft}>
              {signed(b)}
            </m.text>
            {horizontal ? (
              <text className="wf-label" x={padV.a - 8} y={r.y + r.height / 2 + 4} textAnchor="end">{b.label}</text>
            ) : (
              <text className="wf-label" x={r.x + r.width / 2} y={H - padV.b + 20} textAnchor="middle">{b.label}</text>
            )}
          </g>
        );
      })}
    </svg>
  );
}
