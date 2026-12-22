import { BadgeCheck, FlaskConical } from "lucide-react";
import type { DataSource } from "../lib/data";
import "./SourceBadge.css";

/** Says where a dataset came from, so synthetic numbers are never mistaken for real ones. */
export function SourceBadge({ source, detail: custom }: { source: DataSource; detail?: string }) {
  const real = source.kind === "real";
  const detail = custom ?? (real
    ? `Real runs from environment "${source.environment}"${source.runs ? `, n=${source.runs}` : ""}.`
    : `Parline's real hook on scripted runs (environment "${source.environment}"): a scripted model and a fake GitHub. The mechanics are real; the numbers are not measurements.`);
  return (
    <span className={`source source--${source.kind}`} title={detail}>
      {real ? <BadgeCheck size={14} aria-hidden="true" /> : <FlaskConical size={14} aria-hidden="true" />}
      <span>{source.label}{real && source.runs ? `, n=${source.runs}` : ""}</span>
      <span className="sr-only">. {detail}</span>
    </span>
  );
}
