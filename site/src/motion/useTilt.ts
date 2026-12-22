import { useMotionValue, useReducedMotion, useSpring, useTransform } from "motion/react";
import type { PointerEvent } from "react";
import { spring } from "../lib/motion";
import { useMedia } from "../lib/useMedia";

/**
 * A card that leans toward the pointer, at most `max` degrees, on a soft spring. Fine
 * pointers only and never with reduced motion: on touch it would fight the scroll.
 * Pointer moves write MotionValues, so a hover never re-renders React.
 */
export function useTilt(max = 6) {
  const fine = useMedia("(pointer: fine)");
  const reduced = useReducedMotion();
  const on = fine && !reduced;
  const px = useMotionValue(0);
  const py = useMotionValue(0);
  const rotateY = useSpring(useTransform(px, [-0.5, 0.5], [-max, max]), spring.soft);
  const rotateX = useSpring(useTransform(py, [-0.5, 0.5], [max, -max]), spring.soft);

  const onPointerMove = (e: PointerEvent<HTMLElement>) => {
    if (!on) return;
    const r = e.currentTarget.getBoundingClientRect();
    px.set((e.clientX - r.left) / r.width - 0.5);
    py.set((e.clientY - r.top) / r.height - 0.5);
  };
  const onPointerLeave = () => {
    px.set(0);
    py.set(0);
  };
  return {
    style: on ? { rotateX, rotateY, transformPerspective: 900 } : undefined,
    onPointerMove,
    onPointerLeave,
  };
}
