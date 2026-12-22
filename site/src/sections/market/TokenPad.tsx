import { useRef, useState, type PointerEvent } from "react";
import "./TokenPad.css";

/*
 * Two token counts on one pad: input along x, output along y (both on log scales, more to the
 * right and up). Drag the puck and every host's price moves at once. The two range sliders
 * beside it stay the keyboard and screen-reader path, so the pad itself is presentational.
 */

export const PAD = { inMin: 100, inMax: 20000, outMin: 10, outMax: 2000 } as const;

const toFrac = (v: number, lo: number, hi: number) => Math.log(v / lo) / Math.log(hi / lo);
const fromFrac = (f: number, lo: number, hi: number) => lo * Math.pow(hi / lo, Math.min(1, Math.max(0, f)));
const snap = (v: number, step: number) => Math.max(step, Math.round(v / step) * step);

export function padPosition(tin: number, tout: number): { x: number; y: number } {
  return { x: toFrac(tin, PAD.inMin, PAD.inMax), y: 1 - toFrac(tout, PAD.outMin, PAD.outMax) };
}

export function padTokens(x: number, y: number): { tin: number; tout: number } {
  return {
    tin: Math.min(PAD.inMax, snap(fromFrac(x, PAD.inMin, PAD.inMax), 100)),
    tout: Math.min(PAD.outMax, snap(fromFrac(1 - y, PAD.outMin, PAD.outMax), 2)),
  };
}

export function TokenPad({ tin, tout, onChange }: { tin: number; tout: number; onChange: (tin: number, tout: number) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState(false);
  const pos = padPosition(tin, tout);

  const set = (e: PointerEvent<HTMLDivElement>) => {
    const r = ref.current?.getBoundingClientRect();
    if (!r || r.width === 0 || r.height === 0) return;
    const t = padTokens((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height);
    onChange(t.tin, t.tout);
  };

  return (
    <div
      ref={ref}
      className={`tpad${dragging ? " is-dragging" : ""}`}
      aria-hidden="true"
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        setDragging(true);
        set(e);
      }}
      onPointerMove={(e) => {
        if (dragging) set(e);
      }}
      onPointerUp={() => setDragging(false)}
      onPointerCancel={() => setDragging(false)}
    >
      <span className="tpad__axis tpad__axis--x">input tokens →</span>
      <span className="tpad__axis tpad__axis--y">output tokens →</span>
      <span className="tpad__cross" style={{ left: `${pos.x * 100}%`, top: `${pos.y * 100}%` }} />
      <span
        className={`tpad__puck${pos.y < 0.3 ? " is-below" : ""}${pos.x > 0.78 ? " is-right" : pos.x < 0.22 ? " is-left" : ""}`}
        style={{ left: `${pos.x * 100}%`, top: `${pos.y * 100}%` }}
      >
        <span className="tpad__label tabular">{tin.toLocaleString("en-US")} / {tout.toLocaleString("en-US")}</span>
      </span>
    </div>
  );
}
