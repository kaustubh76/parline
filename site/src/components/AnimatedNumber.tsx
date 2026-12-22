import { animate, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";

interface Props {
  value: number | null;
  format: (n: number) => string;
  /** Shown when value is null. */
  empty?: string;
  className?: string;
}

/** Tweens between values. Assistive tech reads only the settled value. */
export function AnimatedNumber({ value, format, empty = "–", className }: Props) {
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(value);
  const from = useRef(value);

  useEffect(() => {
    if (value === null || from.current === null || reduced) {
      from.current = value;
      setShown(value);
      return;
    }
    const controls = animate(from.current, value, {
      duration: 0.6,
      ease: [0.16, 1, 0.3, 1],
      onUpdate: (v) => setShown(v),
    });
    from.current = value;
    return () => controls.stop();
  }, [value, reduced]);

  return (
    <span className={["tabular", className].filter(Boolean).join(" ")}>
      <span aria-hidden="true">{shown === null ? empty : format(shown)}</span>
      <span className="sr-only">{value === null ? empty : format(value)}</span>
    </span>
  );
}
