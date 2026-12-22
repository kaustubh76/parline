import { GripVertical, MessageSquare, Trash2, Wrench } from "lucide-react";
import { AnimatePresence, m, useDragControls } from "motion/react";
import { Reorder } from "motion/react-m";
import { useId } from "react";
import { Toggle } from "../../components/Toggle";
import { UsdInput } from "../../components/UsdInput";
import { OUTCOMES, type Outcome } from "../../lib/ledger";
import { spring } from "../../lib/motion";
import { isFailed, TOOLS, type PlayStep, type Tool } from "../../lib/playground";

interface ItemProps {
  step: PlayStep;
  index: number;
  isWaste: boolean;
  isTop: boolean;
  hintId: string;
  onChange: (s: PlayStep) => void;
  onRemove: () => void;
  canRemove: boolean;
}

function StepItem({ step, index, isWaste, isTop, hintId, onChange, onRemove, canRemove }: ItemProps) {
  const controls = useDragControls();
  const n = index + 1;
  const name = step.kind === "chat" ? `model call, step ${n}` : `tool call ${step.name}, step ${n}`;
  return (
    <Reorder.Item
      value={step}
      dragListener={false}
      dragControls={controls}
      className={`pg-step pg-step--${step.kind}${isWaste ? " is-waste" : ""}${isTop ? " is-top" : ""}${step.kind === "tool" && isFailed(step.outcome) ? " is-failed" : ""}`}
      initial={{ opacity: 0, y: -8, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, x: 40, transition: { duration: 0.2 } }}
      whileDrag={{ scale: 1.02, boxShadow: "0 18px 40px -16px rgb(0 0 0 / 0.55)" }}
      transition={spring.snappy}
      aria-label={name}
      aria-describedby={hintId}
    >
      <button
        type="button"
        className="pg-step__grip"
        onPointerDown={(e) => controls.start(e)}
        aria-label={`Drag ${name}`}
        tabIndex={-1}
      >
        <GripVertical size={16} aria-hidden="true" />
      </button>
      <span className="pg-step__n mono" aria-hidden="true">{String(n).padStart(2, "0")}</span>
      <span className="pg-step__icon" aria-hidden="true">
        {step.kind === "chat" ? <MessageSquare size={15} /> : <Wrench size={15} />}
      </span>
      <div className="pg-step__body">
        {step.kind === "chat" ? (
          <>
            <UsdInput label={`Market-mid cost of step ${n}`} hideLabel value={step.mid} onChange={(mid) => onChange({ ...step, mid })} />
            <Toggle
              checked={step.paid !== null}
              onChange={(on) => onChange({ ...step, paid: on ? step.mid : null })}
              label="paid"
            />
            {step.paid !== null && (
              <UsdInput label={`Paid for step ${n}`} hideLabel value={step.paid} onChange={(paid) => onChange({ ...step, paid })} />
            )}
          </>
        ) : (
          <>
            <select
              className="pg-select mono"
              aria-label={`Tool for step ${n}`}
              value={step.name}
              onChange={(e) => onChange({ ...step, name: e.target.value as Tool })}
            >
              {TOOLS.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <select
              className={`pg-select mono pg-outcome${isFailed(step.outcome) ? " is-failed" : ""}`}
              aria-label={`Outcome of step ${n}`}
              value={step.outcome}
              onChange={(e) => onChange({ ...step, outcome: e.target.value as Outcome })}
            >
              {OUTCOMES.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          </>
        )}
      </div>
      <span className="pg-step__tags">
        <AnimatePresence initial={false}>
          {isWaste && (
            <m.span key="w" className="pg-tag pg-tag--waste" initial={{ scale: 0.5, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.5, opacity: 0 }} transition={spring.bouncy}>waste</m.span>
          )}
          {isTop && (
            <m.span key="t" className="pg-tag pg-tag--top" initial={{ scale: 0.5, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} exit={{ scale: 0.5, opacity: 0 }} transition={spring.bouncy}>top span</m.span>
          )}
        </AnimatePresence>
      </span>
      <button type="button" className="pg-step__x" onClick={onRemove} disabled={!canRemove} aria-label={`Remove step ${n}`}>
        <Trash2 size={15} aria-hidden="true" />
      </button>
    </Reorder.Item>
  );
}

interface Props {
  steps: PlayStep[];
  waste: Set<string>;
  topSpan: string;
  onReorder: (steps: PlayStep[]) => void;
  onChange: (s: PlayStep) => void;
  onRemove: (id: string) => void;
}

export function StepList({ steps, waste, topSpan, onReorder, onChange, onRemove }: Props) {
  const hintId = useId();
  return (
    <>
      <p id={hintId} className="pg-hint">
        Drag a step by its handle, or focus it and press <kbd>Space</kbd>, then <kbd>↑</kbd> <kbd>↓</kbd>; <kbd>Esc</kbd> puts it back.
      </p>
      <Reorder.Group axis="y" values={steps} onReorder={onReorder} className="pg-steps" aria-label="Steps of the run, in time order">
        <AnimatePresence initial={false}>
          {steps.map((s, i) => (
            <StepItem
              key={s.id}
              step={s}
              index={i}
              isWaste={waste.has(s.id)}
              isTop={s.id === topSpan}
              hintId={hintId}
              onChange={onChange}
              onRemove={() => onRemove(s.id)}
              canRemove={steps.length > 1}
            />
          ))}
        </AnimatePresence>
      </Reorder.Group>
    </>
  );
}
