import { m } from "motion/react";
import { useId, type ReactNode } from "react";
import { spring } from "../lib/motion";
import "./Segmented.css";

export interface SegmentOption<T extends string> {
  value: T;
  label: ReactNode;
  hint?: string;
}

interface Props<T extends string> {
  /** Accessible name of the group. */
  label: string;
  options: readonly SegmentOption<T>[];
  value: T;
  onChange: (value: T) => void;
  size?: "sm" | "md";
  /** One row that scrolls sideways instead of wrapping (many options). */
  scroll?: boolean;
}

/** A radio group drawn as segments; native radios give arrow-key moves and form semantics. */
export function Segmented<T extends string>({ label, options, value, onChange, size = "md", scroll = false }: Props<T>) {
  const name = useId();
  return (
    <div className={`seg seg--${size}${scroll ? " seg--scroll" : ""}`} role="radiogroup" aria-label={label}>
      {options.map((o) => {
        const checked = o.value === value;
        return (
          <label key={o.value} className={`seg__opt${checked ? " is-on" : ""}`} title={o.hint}>
            <input
              type="radio"
              name={name}
              value={o.value}
              checked={checked}
              onChange={() => onChange(o.value)}
              className="seg__input"
            />
            {checked && <m.span layoutId={`${name}-pill`} className="seg__pill" transition={spring.snappy} />}
            <span className="seg__label">{o.label}</span>
          </label>
        );
      })}
    </div>
  );
}
