import type { CSSProperties, ReactNode } from "react";
import "./Sticker.css";

export type StickerTone = "yellow" | "pink" | "mint" | "violet" | "orange" | "paper";

interface Props {
  children: ReactNode;
  tone?: StickerTone;
  /** Resting tilt in degrees; hover flips it the other way with a little bounce. */
  tilt?: number;
  icon?: ReactNode;
  className?: string;
}

/** A label that looks stuck on: outline, hard shadow, a slight tilt. Ink text on every tone
 * except violet (white): 13.0 / 6.7 / 11.5 / 5.05 / 8.0 / 17.7 to 1. */
export function Sticker({ children, tone = "yellow", tilt = -3, icon, className }: Props) {
  return (
    <span
      className={["sticker", `sticker--${tone}`, className].filter(Boolean).join(" ")}
      style={{ "--tilt": `${tilt}deg` } as CSSProperties}
    >
      {icon && <span className="sticker__icon" aria-hidden="true">{icon}</span>}
      {children}
    </span>
  );
}
