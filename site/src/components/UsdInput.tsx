import { Minus, Plus } from "lucide-react";
import { useId, useState } from "react";
import "./UsdInput.css";

interface Props {
  label: string;
  value: number;
  onChange: (v: number) => void;
  step?: number;
  min?: number;
  max?: number;
  /** Visually hide the label (it stays the accessible name). */
  hideLabel?: boolean;
  /** Not money: a plain count (par calls). */
  plain?: boolean;
}

const round = (v: number, step: number) => Number((Math.round(v / step) * step).toFixed(8));

/** A number field with − / + steppers. Free typing is kept until it parses. */
export function UsdInput({ label, value, onChange, step = 0.0001, min = 0, max = 1, hideLabel, plain }: Props) {
  const id = useId();
  const [text, setText] = useState(String(value));
  const [seen, setSeen] = useState(value);
  // Follow outside changes (presets, steppers) during render, React's pattern for state
  // derived from a prop; keep the user's own typing when it already means this value.
  if (seen !== value) {
    setSeen(value);
    if (Number(text) !== value) setText(String(value));
  }
  const set = (v: number) => onChange(Math.min(max, Math.max(min, round(v, step))));
  return (
    <div className={`usd${plain ? " usd--plain" : ""}`}>
      <label htmlFor={id} className={hideLabel ? "sr-only" : "usd__label"}>{label}</label>
      <div className="usd__box">
        <button type="button" className="usd__btn" onClick={() => set(value - step)} disabled={value <= min} aria-label={`Decrease ${label}`}>
          <Minus size={13} aria-hidden="true" />
        </button>
        {!plain && <span className="usd__cur" aria-hidden="true">$</span>}
        <input
          id={id}
          className="usd__input tabular"
          type="number"
          inputMode="decimal"
          step={step}
          min={min}
          max={max}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            const v = Number(e.target.value);
            if (e.target.value.trim() !== "" && Number.isFinite(v) && v >= min && v <= max) onChange(v);
          }}
          onBlur={() => setText(String(value))}
        />
        <button type="button" className="usd__btn" onClick={() => set(value + step)} disabled={value >= max} aria-label={`Increase ${label}`}>
          <Plus size={13} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
