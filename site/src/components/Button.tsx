import { LoaderCircle } from "lucide-react";
import { m, useMotionValue, useReducedMotion, useSpring } from "motion/react";
import type { MouseEvent, PointerEvent, ReactNode } from "react";
import { spring } from "../lib/motion";
import "./Button.css";

type Variant = "primary" | "secondary" | "ghost";
type Size = "sm" | "md" | "lg";

interface Common {
  children: ReactNode;
  variant?: Variant;
  size?: Size;
  icon?: ReactNode;
  iconRight?: ReactNode;
  /** Drift toward the pointer (fine pointers only, never with reduced motion). */
  magnetic?: boolean;
  className?: string;
  "aria-label"?: string;
}

interface AsButton extends Common {
  href?: undefined;
  onClick?: (e: MouseEvent<HTMLButtonElement>) => void;
  type?: "button" | "submit";
  disabled?: boolean;
  loading?: boolean;
  pressed?: boolean;
}

interface AsLink extends Common {
  href: string;
  external?: boolean;
  onClick?: (e: MouseEvent<HTMLAnchorElement>) => void;
}

export type ButtonProps = AsButton | AsLink;

const finePointer = () => typeof window !== "undefined" && window.matchMedia("(pointer: fine)").matches;

export function Button(props: ButtonProps) {
  const { children, variant = "secondary", size = "md", icon, iconRight, magnetic, className } = props;
  const reduced = useReducedMotion();
  const x = useSpring(useMotionValue(0), spring.soft);
  const y = useSpring(useMotionValue(0), spring.soft);
  const pull = magnetic && !reduced;

  const onPointerMove = (e: PointerEvent<HTMLElement>) => {
    if (!pull || !finePointer()) return;
    const r = e.currentTarget.getBoundingClientRect();
    x.set(((e.clientX - r.left) / r.width - 0.5) * 10);
    y.set(((e.clientY - r.top) / r.height - 0.5) * 8);
  };
  const onPointerLeave = () => {
    x.set(0);
    y.set(0);
  };

  const cls = ["btn", `btn--${variant}`, `btn--${size}`, className].filter(Boolean).join(" ");
  // The face lifts off a hard shadow on hover and presses into it on click (CSS transforms);
  // the root only carries the optional magnetic drift, so the two never fight over transform.
  const inner = (
    <span className="btn__face">
      <span className="btn__sheen" aria-hidden="true" />
      {icon && <span className="btn__icon" aria-hidden="true">{icon}</span>}
      <span className="btn__label">{children}</span>
      {iconRight && <span className="btn__icon btn__icon--right" aria-hidden="true">{iconRight}</span>}
    </span>
  );
  const motionProps = {
    className: cls,
    style: pull ? { x, y } : undefined,
    onPointerMove,
    onPointerLeave,
    "aria-label": props["aria-label"],
  };

  if (props.href !== undefined) {
    const external = props.external ?? false;
    return (
      <m.a
        {...motionProps}
        href={props.href}
        onClick={props.onClick}
        {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      >
        {inner}
        {external && <span className="sr-only"> (opens in a new tab)</span>}
      </m.a>
    );
  }
  const { onClick, type = "button", disabled, loading, pressed } = props;
  return (
    <m.button
      {...motionProps}
      type={type}
      onClick={onClick}
      disabled={disabled ?? loading}
      aria-busy={loading ?? undefined}
      aria-pressed={pressed}
      data-loading={loading ? "" : undefined}
    >
      {loading ? (
        <span className="btn__face">
          <span className="btn__icon btn__spin" aria-hidden="true"><LoaderCircle size={16} /></span>
          <span className="btn__label">{children}</span>
        </span>
      ) : (
        inner
      )}
    </m.button>
  );
}
