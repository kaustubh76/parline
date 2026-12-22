import { m } from "motion/react";
import { useId, type ReactNode } from "react";
import { spring } from "../lib/motion";
import "./Toggle.css";

interface Props {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: ReactNode;
  description?: ReactNode;
  disabled?: boolean;
}

export function Toggle({ checked, onChange, label, description, disabled }: Props) {
  const id = useId();
  return (
    <div className={`toggle${disabled ? " is-disabled" : ""}`}>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={checked}
        aria-describedby={description ? `${id}-d` : undefined}
        disabled={disabled}
        className={`toggle__track${checked ? " is-on" : ""}`}
        onClick={() => onChange(!checked)}
      >
        <m.span className="toggle__knob" layout transition={spring.bouncy} />
      </button>
      <label htmlFor={id} className="toggle__text">
        <span className="toggle__label">{label}</span>
        {description && <span id={`${id}-d`} className="toggle__desc">{description}</span>}
      </label>
    </div>
  );
}
