import { CircleCheck, OctagonAlert, TriangleAlert } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { AnimatedNumber } from "../../components/AnimatedNumber";
import { CauseTag, VerdictChip } from "../../components/Chip";
import { COMPONENTS } from "../../lib/ledger";
import { money } from "../../lib/money";
import { spring } from "../../lib/motion";
import type { Evaluation, PlayState } from "../../lib/playground";

const ratioFmt = (r: number) => `${r.toFixed(2)}×`;

export function Readout({ evaluation, state }: { evaluation: Evaluation; state: PlayState }) {
  const { ledger, verdict, issue, quiet } = evaluation;
  const stepNo = (id: string) => state.steps.findIndex((s) => s.id === id) + 1;
  const parts = COMPONENTS.filter((c) => c !== "failure" || state.broken);
  const sum = parts.reduce((s, c) => s + (ledger.components[c] ?? 0), 0);
  const hasLedger = ledger.over_par !== null && Object.keys(ledger.components).length > 0;
  const ok = hasLedger && Math.abs(sum - (ledger.over_par ?? 0)) < 1e-9;

  return (
    <div className="pg-readout">
      <div className="pg-headline">
        <VerdictChip verdict={verdict} large />
        <span className="pg-ratio">
          <AnimatedNumber value={ledger.ratio} format={ratioFmt} empty="–" />
          <span className="pg-ratio__unit">par</span>
        </span>
      </div>
      <dl className="pg-figures">
        <div><dt>actual</dt><dd><AnimatedNumber value={ledger.cost_actual} format={money} /></dd></div>
        <div><dt>par</dt><dd><AnimatedNumber value={state.broken ? null : ledger.par} format={money} empty="not used" /></dd></div>
        <div><dt>over par</dt><dd><AnimatedNumber value={ledger.over_par} format={money} /></dd></div>
        <div><dt>efficiency</dt><dd><AnimatedNumber value={ledger.ratio ? 1 / ledger.ratio : null} format={(e) => `${Math.round(e * 100)}%`} /></dd></div>
      </dl>

      {hasLedger && (
        <div className="pg-identity" aria-label="The ledger identity">
          <span className="pg-identity__terms">
            {state.broken ? (
              <><CauseTag cause="failure" /> <span className="tabular">{money(ledger.components.failure ?? 0)}</span> = actual</>
            ) : (
              parts.filter((c) => c !== "failure").map((c, i) => (
                <span key={c} className="pg-identity__term">
                  {i > 0 && <span className="pg-op" aria-hidden="true">+</span>}
                  <CauseTag cause={c} />
                  <span className="tabular">{money(ledger.components[c] ?? 0)}</span>
                </span>
              ))
            )}
          </span>
          <span className="pg-identity__eq">
            = <span className="tabular">{money(ledger.cost_actual ?? 0)}</span> − <span className="tabular">{money(state.broken ? 0 : ledger.par ?? 0)}</span> = <strong className="tabular">{money(ledger.over_par ?? 0)}</strong>
            {ok && <m.span key={money(sum)} className="pg-check" initial={{ scale: 0.4, rotate: -40 }} animate={{ scale: 1, rotate: 0 }} transition={spring.bouncy}><CircleCheck size={16} aria-label="adds up exactly" /></m.span>}
          </span>
        </div>
      )}

      {ledger.dominant !== "none" && (
        <p className="pg-dominant">
          <span>Dominant cause</span> <CauseTag cause={ledger.dominant} /> <span>· the span carrying most of it is <strong>step {stepNo(ledger.top_span)}</strong></span>
        </p>
      )}

      <AnimatePresence mode="wait" initial={false}>
        {issue ? (
          <m.div key={issue.title} className={`pg-issue pg-issue--${issue.level}`} initial={{ opacity: 0, y: 10, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -6 }} transition={spring.snappy}>
            <div className="pg-issue__head">
              {issue.level === "error" ? <OctagonAlert size={16} aria-hidden="true" /> : <TriangleAlert size={16} aria-hidden="true" />}
              <span>{issue.kind === "blind" ? "Blind spend" : "Over par"} issue in Sentry · {issue.level}</span>
            </div>
            <p className="pg-issue__title mono">{issue.title}</p>
            <div className="pg-issue__meta">
              <span className="muted">fingerprint</span>
              {issue.fingerprint.map((f, i) => <code key={`${f}-${i}`}>{f}</code>)}
            </div>
            <p className="pg-issue__meta muted">Opens on step {stepNo(ledger.top_span)}, the span that carried most of it.</p>
          </m.div>
        ) : (
          <m.p key={quiet ?? "none"} className="pg-quiet" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
            <strong>No issue.</strong> {quiet ?? "Nothing to raise."}
          </m.p>
        )}
      </AnimatePresence>
    </div>
  );
}
