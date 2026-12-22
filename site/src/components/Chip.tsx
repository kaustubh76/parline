import { CircleCheck, CircleDashed, CircleHelp, OctagonAlert, TriangleAlert, X } from "lucide-react";
import type { ReactNode } from "react";
import type { Verdict } from "../lib/ledger";
import type { Component } from "../lib/money";
import "./Chip.css";

export function Chip({ children, onRemove, removeLabel, tone = "neutral" }: {
  children: ReactNode;
  onRemove?: () => void;
  removeLabel?: string;
  tone?: "neutral" | "accent";
}) {
  return (
    <span className={`chip chip--${tone}`}>
      <span>{children}</span>
      {onRemove && (
        <button type="button" className="chip__x" onClick={onRemove} aria-label={removeLabel ?? "Remove"}>
          <X size={12} strokeWidth={2.5} aria-hidden="true" />
        </button>
      )}
    </span>
  );
}

export const CAUSE_LABEL: Record<Component, string> = {
  failure: "failure",
  waste: "waste",
  detour: "detour",
  bloat: "bloat",
  provider: "provider",
};

/** Colour swatch plus name: a cause is never shown by colour alone. */
export function CauseTag({ cause, children }: { cause: Component; children?: ReactNode }) {
  return (
    <span className="cause-tag">
      <span className={`cause-swatch cause-swatch--${cause}`} aria-hidden="true" />
      <span>{children ?? CAUSE_LABEL[cause]}</span>
    </span>
  );
}

const VERDICT: Record<Verdict, { label: string; tone: string; icon: ReactNode }> = {
  on_par: { label: "on par", tone: "good", icon: <CircleCheck size={14} /> },
  over_par: { label: "over par", tone: "warning", icon: <TriangleAlert size={14} /> },
  far_over_par: { label: "far over par", tone: "serious", icon: <TriangleAlert size={14} /> },
  blind: { label: "blind spend", tone: "critical", icon: <OctagonAlert size={14} /> },
  no_par_yet: { label: "no par yet", tone: "neutral", icon: <CircleDashed size={14} /> },
  unpriced: { label: "unpriced", tone: "neutral", icon: <CircleHelp size={14} /> },
};

/** Run verdict in the status palette, always icon + label. */
export function VerdictChip({ verdict, large = false }: { verdict: Verdict; large?: boolean }) {
  const v = VERDICT[verdict];
  return (
    <span className={`verdict verdict--${v.tone}${large ? " verdict--lg" : ""}`} data-verdict={verdict}>
      <span aria-hidden="true" className="verdict__icon">{v.icon}</span>
      {v.label}
    </span>
  );
}
