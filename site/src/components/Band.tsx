import type { HTMLAttributes, ReactNode } from "react";
import "./Band.css";

export type BandTone = "ink" | "violet" | "pink" | "yellow" | "mint" | "orange" | "cream";
export type BandEdge = "wave" | "zigzag" | "scallop" | "none";

interface Props extends HTMLAttributes<HTMLElement> {
  tone: BandTone;
  /** The shape this band bites into the band above it with. */
  edge?: BandEdge;
  as?: "section" | "div" | "footer";
  children: ReactNode;
}

/**
 * A full-bleed colour block. Its tone class redefines the text, surface and tactile tokens
 * (tokens.css), so every component inside reads right without knowing the colour. The
 * optional edge is a masked strip that drifts sideways (transform only, pausable).
 */
export function Band({ tone, edge = "none", as: Tag = "section", className, children, ...rest }: Props) {
  const cls = ["band", `band--${tone}`, edge !== "none" ? "band--edged" : "", className].filter(Boolean).join(" ");
  return (
    <Tag className={cls} {...rest}>
      {edge !== "none" && (
        <span className={`band__edge band__edge--${edge}`} aria-hidden="true">
          <span className="band__edge-strip" />
        </span>
      )}
      {children}
    </Tag>
  );
}
