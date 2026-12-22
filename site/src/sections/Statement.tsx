import { FastForward, RotateCcw } from "lucide-react";
import { useInView, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { Button } from "../components/Button";
import { CopyButton } from "../components/CopyButton";
import { Section } from "../components/Section";
import { Segmented } from "../components/Segmented";
import { SourceBadge } from "../components/SourceBadge";
import { DEMO } from "../lib/data";
import "./Statement.css";

const LINE_MS = 55;

export function Statement() {
  const set = DEMO.statement_set;
  const pairs = set.statements.map((s) => ({ value: `${s.from}→${s.to}`, label: `${s.from.split("@")[1] ?? s.from} → ${s.to.split("@")[1] ?? s.to}`, s }));
  const [key, setKey] = useState(pairs.at(-1)?.value ?? "");
  const current = pairs.find((p) => p.value === key)?.s ?? set.statements[0];
  const lines = current ? current.text.split("\n") : [];
  const reduced = useReducedMotion() ?? false;
  const ref = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { amount: 0.3 });
  const [shown, setShown] = useState(() => (reduced ? Number.MAX_SAFE_INTEGER : 0));

  useEffect(() => {
    if (!inView || shown >= lines.length) return;
    const t = window.setTimeout(() => setShown((n) => n + 1), LINE_MS);
    return () => window.clearTimeout(t);
  }, [inView, shown, lines.length]);

  const typing = shown < lines.length;
  const command = current ? `parline statement --jsonl out/runs.jsonl --from ${current.from} --to ${current.to}` : "";
  const choose = (v: string) => {
    setKey(v);
    setShown(reduced ? Number.MAX_SAFE_INTEGER : 0);
  };

  return (
    <Section
      id="statement"
      eyebrow="Release statement"
      title={<>Spend per <span className="gradient-text">successful</span> run, release to release.</>}
      lede="Runs, success, spend, spend per success with a 90% bootstrap interval, over-par excess, blind share and the shortfall per run, overall and per task. With --fail-above it exits 3, so a pricier release can fail CI."
      aside={<SourceBadge source={set.source} />}
    >
      <div className="stm" ref={ref}>
        <div className="stm__bar">
          <span className="stm__dots" aria-hidden="true"><i /><i /><i /></span>
          <Segmented size="sm" label="Releases compared" value={key} onChange={choose} options={pairs.map(({ value, label }) => ({ value, label }))} />
          <div className="stm__actions">
            {typing ? (
              <Button size="sm" variant="ghost" icon={<FastForward size={14} />} onClick={() => setShown(Number.MAX_SAFE_INTEGER)}>Skip</Button>
            ) : (
              <Button size="sm" variant="ghost" icon={<RotateCcw size={14} />} onClick={() => setShown(reduced ? Number.MAX_SAFE_INTEGER : 0)}>Replay</Button>
            )}
          </div>
        </div>
        <div className="stm__cmd">
          <code><span className="stm__prompt" aria-hidden="true">$</span> {command}</code>
          <CopyButton text={command} label="statement command" />
        </div>
        <pre className="stm__out" tabIndex={0} aria-label={`Statement ${current?.from ?? ""} to ${current?.to ?? ""}`}>
          <span aria-hidden={typing}>
            {lines.slice(0, shown).join("\n")}
            {typing && <span className="stm__cursor">▍</span>}
          </span>
          {typing && <span className="sr-only">{current?.text}</span>}
        </pre>
      </div>
    </Section>
  );
}
