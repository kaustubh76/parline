/**
 * Which shipped datasets a visitor reads as measurements, and whether each is real.
 *
 * The production build (vite.config.ts, plugin "parline-real-data-only") refuses to ship
 * anything this module reports: the hero's runs and the traces and statements must come
 * from the collection (`make site-data REAL=out`), never from scripted or generated runs.
 * Calculators and the detector simulation (playground, token pad, replay) present no
 * measurements and are not listed.
 */

/** Files under src/data whose numbers are presented as runs. */
export const MEASURED = ["runs_field.json", "demo.json"] as const;

export interface NotReal {
  file: string;
  /** "" for a file-level source, else the part that carries it (trace_set, statement_set). */
  part: string;
  kind: string;
  environment: string;
}

interface SourceLike {
  kind?: unknown;
  environment?: unknown;
}

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

/** Every dataset in a file that is not real. A file that names no source at all is
 * reported too: unlabelled numbers are never shipped. */
export function notReal(file: string, doc: unknown): NotReal[] {
  if (!isObject(doc)) return [{ file, part: "", kind: "unreadable", environment: "" }];
  const found: [string, SourceLike][] = [];
  if (isObject(doc.source)) found.push(["", doc.source]);
  for (const [part, value] of Object.entries(doc)) {
    if (isObject(value) && isObject(value.source)) found.push([part, value.source]);
  }
  if (found.length === 0) return [{ file, part: "", kind: "unlabelled", environment: "" }];
  return found
    .filter(([, s]) => s.kind !== "real")
    .map(([part, s]) => ({
      file, part,
      kind: typeof s.kind === "string" ? s.kind : "unlabelled",
      environment: typeof s.environment === "string" ? s.environment : "",
    }));
}

/** Why a production build must stop, or null when every measured dataset is real. */
export function scriptedDataProblem(docs: Readonly<Record<string, unknown>>): string | null {
  const bad = MEASURED.flatMap((file) => notReal(file, docs[file]));
  if (bad.length === 0) return null;
  const list = bad
    .map((b) => `  ${b.file}${b.part ? ` (${b.part})` : ""}: ${b.kind}${b.environment ? `, environment "${b.environment}"` : ""}`)
    .join("\n");
  return (
    "A production build ships only real runs, and these datasets are not:\n" + list + "\n" +
    "Build them from the collection: make site-data REAL=out (see README, Site)."
  );
}
