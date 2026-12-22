import { Plus } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { useId, useState } from "react";
import { spring } from "../lib/motion";
import { Chip } from "./Chip";
import "./Fields.css";

interface Props {
  label: string;
  values: string[];
  onChange: (values: string[]) => void;
  placeholder?: string;
  suggestions?: string[];
  error?: string;
  hint?: string;
  max?: number;
}

const CLEAN = /[^A-Za-z0-9_.:@/-]/g;

/** A list of short names: type and press Enter (or Add); suggestions add with one click. */
export function ChipInput({ label, values, onChange, placeholder, suggestions = [], error, hint, max = 12 }: Props) {
  const id = useId();
  const [text, setText] = useState("");
  const add = (raw: string) => {
    const v = raw.trim().replace(CLEAN, "");
    if (!v || values.includes(v) || values.length >= max) return;
    onChange([...values, v]);
    setText("");
  };
  const open = suggestions.filter((s) => !values.includes(s));
  return (
    <div className={`field${error ? " has-error" : ""}`}>
      <label htmlFor={id} className="field__label">{label}</label>
      <div className="chips">
        <AnimatePresence initial={false}>
          {values.map((v) => (
            <m.span key={v} layout initial={{ scale: 0.6, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.6, opacity: 0 }} transition={spring.bouncy}>
              <Chip onRemove={() => onChange(values.filter((x) => x !== v))} removeLabel={`Remove ${v}`}>{v}</Chip>
            </m.span>
          ))}
        </AnimatePresence>
        <span className="chips__entry">
          <input
            id={id}
            className="chips__input mono"
            value={text}
            placeholder={placeholder}
            spellCheck={false}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${id}-e` : hint ? `${id}-h` : undefined}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === ",") {
                e.preventDefault();
                add(text);
              } else if (e.key === "Backspace" && !text && values.length) {
                onChange(values.slice(0, -1));
              }
            }}
          />
          <button type="button" className="chips__add" onClick={() => add(text)} disabled={!text.trim()} aria-label={`Add to ${label}`}>
            <Plus size={14} aria-hidden="true" />
          </button>
        </span>
      </div>
      {open.length > 0 && (
        <div className="chips__suggest">
          <span className="field__hint">Try:</span>
          {open.map((s) => (
            <button key={s} type="button" className="chips__suggestion mono" onClick={() => add(s)}>+ {s}</button>
          ))}
        </div>
      )}
      {hint && <span id={`${id}-h`} className="field__hint">{hint}</span>}
      {error && <span id={`${id}-e`} className="field__error" role="alert">{error}</span>}
    </div>
  );
}
