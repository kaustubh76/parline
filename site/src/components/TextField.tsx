import { AnimatePresence, m } from "motion/react";
import { useId, type ReactNode } from "react";
import { spring } from "../lib/motion";
import "./Fields.css";

interface Props {
  label: string;
  value: string;
  onChange: (v: string) => void;
  error?: string;
  hint?: ReactNode;
  placeholder?: string;
  mono?: boolean;
  autoComplete?: string;
}

export function TextField({ label, value, onChange, error, hint, placeholder, mono = true, autoComplete = "off" }: Props) {
  const id = useId();
  const describedBy = [error ? `${id}-e` : "", hint ? `${id}-h` : ""].filter(Boolean).join(" ") || undefined;
  return (
    <div className={`field${error ? " has-error" : ""}`}>
      <label htmlFor={id} className="field__label">{label}</label>
      <input
        id={id}
        className={`field__input${mono ? " mono" : ""}`}
        value={value}
        placeholder={placeholder}
        spellCheck={false}
        autoComplete={autoComplete}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
      />
      {hint && <span id={`${id}-h`} className="field__hint">{hint}</span>}
      <AnimatePresence initial={false}>
        {error && (
          <m.span id={`${id}-e`} className="field__error" role="alert" initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={spring.snappy}>
            {error}
          </m.span>
        )}
      </AnimatePresence>
    </div>
  );
}
