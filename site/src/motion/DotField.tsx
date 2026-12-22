import { useEffect, useRef } from "react";
import { useMedia } from "../lib/useMedia";
import { useAmbient } from "./MotionPause";
import "./DotField.css";

interface Props {
  /** Grid pitch in CSS pixels. */
  spacing?: number;
  /** How far the pointer's pull reaches, in CSS pixels. */
  reach?: number;
  className?: string;
}

/**
 * A dot grid behind a section that swells and parts around the pointer.
 *
 * Cost is bounded on purpose: one canvas, device pixel ratio capped at 2, and a frame loop
 * that runs only while the pointer moves over a visible field in a visible tab, then stops
 * once the dots settle (zero work at rest). Coarse pointers, reduced motion and the page's
 * motion pause get the still grid.
 */
export function DotField({ spacing = 28, reach = 150, className }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);
  const ambient = useAmbient();
  const fine = useMedia("(pointer: fine)");
  const live = ambient && fine;

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;

    let w = 0;
    let h = 0;
    let raf = 0;
    let visible = true;
    let rgb: string[] = ["201", "188", "232"];
    const pointer = { x: -1e4, y: -1e4, k: 0, target: 0 };
    const reach2 = reach * reach;

    const readColor = () => {
      const v = getComputedStyle(canvas).getPropertyValue("--dot-color").trim();
      if (v) rgb = v.split(/\s+/);
    };

    const draw = () => {
      ctx.clearRect(0, 0, w, h);
      const [r, g, b] = rgb;
      // Pass 1: every dot at rest, one path, one fill.
      ctx.fillStyle = `rgb(${r} ${g} ${b} / 0.16)`;
      ctx.beginPath();
      const near: [number, number, number][] = [];
      for (let y = spacing / 2; y < h; y += spacing) {
        for (let x = spacing / 2; x < w; x += spacing) {
          const dx = x - pointer.x;
          const dy = y - pointer.y;
          const d2 = dx * dx + dy * dy;
          if (pointer.k > 0.002 && d2 < reach2) {
            near.push([x, y, d2]);
            continue;
          }
          ctx.moveTo(x + 1.1, y);
          ctx.arc(x, y, 1.1, 0, Math.PI * 2);
        }
      }
      ctx.fill();
      // Pass 2: the few dots the pointer touches, pushed outward and brightened (smoothstep).
      for (const [x, y, d2] of near) {
        const d = Math.sqrt(d2) || 1;
        const f = (1 - d / reach) * pointer.k;
        const e = f * f * (3 - 2 * f);
        ctx.fillStyle = `rgb(${r} ${g} ${b} / ${(0.16 + e * 0.74).toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(x + ((x - pointer.x) / d) * e * 11, y + ((y - pointer.y) / d) * e * 11, 1.1 + e * 2, 0, Math.PI * 2);
        ctx.fill();
      }
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      w = rect.width;
      h = rect.height;
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      readColor();
      draw();
    };

    // One frame per pointer move (rAF-coalesced); the loop keeps going only while the swell
    // is still easing in or out, so a resting pointer costs nothing.
    const tick = () => {
      raf = 0;
      pointer.k += (pointer.target - pointer.k) * 0.14;
      if (Math.abs(pointer.target - pointer.k) <= 0.002) pointer.k = pointer.target;
      draw();
      if (pointer.k !== pointer.target) raf = requestAnimationFrame(tick);
    };
    const kick = () => {
      if (!raf && visible && !document.hidden) raf = requestAnimationFrame(tick);
    };

    const onMove = (e: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      pointer.x = e.clientX - rect.left;
      pointer.y = e.clientY - rect.top;
      const inside = pointer.x > -reach && pointer.y > -reach && pointer.x < w + reach && pointer.y < h + reach;
      pointer.target = inside ? 1 : 0;
      kick();
    };
    const onLeave = (e: MouseEvent) => {
      if (e.relatedTarget) return; // still inside the window
      pointer.target = 0;
      kick();
    };

    const ro = new ResizeObserver(resize);
    ro.observe(canvas);
    const io = new IntersectionObserver(([entry]) => {
      visible = entry?.isIntersecting ?? true;
    });
    io.observe(canvas);
    const mo = new MutationObserver(() => {
      readColor();
      draw();
    });
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    if (live) {
      window.addEventListener("pointermove", onMove, { passive: true });
      document.addEventListener("mouseout", onLeave);
    }
    resize();

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      io.disconnect();
      mo.disconnect();
      window.removeEventListener("pointermove", onMove);
      document.removeEventListener("mouseout", onLeave);
    };
  }, [live, spacing, reach]);

  return <canvas ref={ref} className={["dotfield", className].filter(Boolean).join(" ")} aria-hidden="true" />;
}
