import { m } from "motion/react";
import type { ReactNode } from "react";
import { fadeUp, reveal, stagger } from "../lib/motion";
import { Band, type BandEdge, type BandTone } from "./Band";
import "./Section.css";

interface Props {
  id: string;
  eyebrow: string;
  title: ReactNode;
  lede?: ReactNode;
  children: ReactNode;
  className?: string;
  /** Right-aligned extras in the header (badges, actions). */
  aside?: ReactNode;
  /** The colour block this section floods to (default: the page base). */
  tone?: BandTone;
  /** How it bites into the section above. */
  edge?: BandEdge;
  /** The one thing to try here ("Drag the par line"), shown under the lede. */
  hint?: ReactNode;
  /** content-visibility on the body (default): off where an interaction leaves the box. */
  contain?: boolean;
}

export function Section({ id, eyebrow, title, lede, children, className, aside, tone = "ink", edge = "none", hint, contain = true }: Props) {
  return (
    <Band tone={tone} edge={edge} id={id} className={["section", className].filter(Boolean).join(" ")} aria-labelledby={`${id}-title`}>
      <div className={contain ? "container cv" : "container"}>
        <m.header className="section__head" variants={stagger(0.08)} {...reveal}>
          <div className="section__titles">
            <m.span className="eyebrow" variants={fadeUp}>{eyebrow}</m.span>
            <m.h2 id={`${id}-title`} className="section__title" variants={fadeUp}>{title}</m.h2>
            {lede && <m.p className="section__lede" variants={fadeUp}>{lede}</m.p>}
            {hint && <m.div className="section__hint" variants={fadeUp}>{hint}</m.div>}
          </div>
          {aside && <m.div className="section__aside" variants={fadeUp}>{aside}</m.div>}
        </m.header>
        {children}
      </div>
    </Band>
  );
}
