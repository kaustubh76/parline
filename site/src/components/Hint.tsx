import { Hand } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import type { ReactNode } from "react";
import { spring } from "../lib/motion";
import "./Hint.css";

interface Props {
  children: ReactNode;
  /** Once the user has done the thing, the hint bows out. */
  done?: boolean;
  icon?: ReactNode;
  className?: string;
}

/** "Drag the par line": a nudge toward the one thing to try first. The hand nudges a few
 * times, then rests (finite, so it never needs a pause control). */
export function Hint({ children, done = false, icon, className }: Props) {
  return (
    <AnimatePresence initial={false}>
      {!done && (
        <m.span
          className={["hint", className].filter(Boolean).join(" ")}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, scale: 0.9, transition: { duration: 0.18 } }}
          transition={spring.soft}
        >
          <span className="hint__icon" aria-hidden="true">{icon ?? <Hand size={16} />}</span>
          {children}
        </m.span>
      )}
    </AnimatePresence>
  );
}
