import { m } from "motion/react";
import type { ReactNode } from "react";
import { fadeUp, reveal, stagger } from "../lib/motion";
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
}

export function Section({ id, eyebrow, title, lede, children, className, aside }: Props) {
  return (
    <section id={id} className={["section", className].filter(Boolean).join(" ")} aria-labelledby={`${id}-title`}>
      <div className="container">
        <m.header className="section__head" variants={stagger(0.08)} {...reveal}>
          <div className="section__titles">
            <m.span className="eyebrow" variants={fadeUp}>{eyebrow}</m.span>
            <m.h2 id={`${id}-title`} className="section__title" variants={fadeUp}>{title}</m.h2>
            {lede && <m.p className="section__lede" variants={fadeUp}>{lede}</m.p>}
          </div>
          {aside && <m.div className="section__aside" variants={fadeUp}>{aside}</m.div>}
        </m.header>
        {children}
      </div>
    </section>
  );
}
