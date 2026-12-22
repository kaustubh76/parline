import type { HTMLAttributes, PointerEvent, ReactNode } from "react";
import "./Card.css";

interface Props extends HTMLAttributes<HTMLDivElement> {
  children: ReactNode;
  /** A light that follows the pointer across the card. */
  spotlight?: boolean;
  padded?: boolean;
}

export function Card({ children, spotlight = true, padded = true, className, onPointerMove, ...rest }: Props) {
  const move = (e: PointerEvent<HTMLDivElement>) => {
    if (spotlight) {
      const r = e.currentTarget.getBoundingClientRect();
      e.currentTarget.style.setProperty("--mx", `${e.clientX - r.left}px`);
      e.currentTarget.style.setProperty("--my", `${e.clientY - r.top}px`);
    }
    onPointerMove?.(e);
  };
  const cls = ["card", spotlight ? "card--spot" : "", padded ? "card--pad" : "", className].filter(Boolean).join(" ");
  return (
    <div className={cls} onPointerMove={move} {...rest}>
      {children}
    </div>
  );
}
