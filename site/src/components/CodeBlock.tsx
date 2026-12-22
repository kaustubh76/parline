import { m } from "motion/react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { changedLines, highlight, type CodeLanguage } from "../lib/highlight";
import { spring } from "../lib/motion";
import { CopyButton } from "./CopyButton";
import "./CodeBlock.css";

interface Props {
  code: string;
  language: CodeLanguage;
  /** File name or caption shown in the header. */
  title?: string;
  /** Accessible name for the copy action. */
  copyLabel?: string;
  /** Flash lines that changed since the last render (live-generated code). */
  flashChanges?: boolean;
  className?: string;
}

const LINE = 1.65; // em, must match .code__pre line-height

export function CodeBlock({ code, language, title, copyLabel, flashChanges = false, className }: Props) {
  const html = useMemo(() => highlight(code, language), [code, language]);
  const previous = useRef<string | null>(null);
  const [flash, setFlash] = useState<{ lines: number[]; key: number }>({ lines: [], key: 0 });

  useEffect(() => {
    if (flashChanges) {
      const lines = changedLines(previous.current, code);
      if (lines.length) setFlash((f) => ({ lines, key: f.key + 1 }));
    }
    previous.current = code;
  }, [code, flashChanges]);

  return (
    <figure className={["code", className].filter(Boolean).join(" ")}>
      <figcaption className="code__bar">
        <span className="code__dots" aria-hidden="true"><i /><i /><i /></span>
        <span className="code__title">{title ?? language}</span>
        <CopyButton text={code} label={copyLabel ?? title ?? "code"} />
      </figcaption>
      <div className="code__body">
        {flash.lines.map((line) => (
          <m.span
            key={`${flash.key}-${line}`}
            className="code__flash"
            aria-hidden="true"
            style={{ top: `calc(${line * LINE}em + var(--code-pad))`, height: `${LINE}em` }}
            initial={{ opacity: 0.9, scaleX: 0.6 }}
            animate={{ opacity: 0, scaleX: 1 }}
            transition={{ duration: 1.4, ease: [0.16, 1, 0.3, 1] }}
          />
        ))}
        <pre className="code__pre" tabIndex={0}>
          <code className={`hljs language-${language}`} dangerouslySetInnerHTML={{ __html: html }} />
        </pre>
      </div>
    </figure>
  );
}

export interface CodeTab {
  id: string;
  label: string;
  code: string;
  language: CodeLanguage;
  title?: string;
}

/** Tabbed code with a sliding underline; arrow keys move between tabs (WAI-ARIA tabs). */
export function CodeTabs({ tabs, initial }: { tabs: CodeTab[]; initial?: string }) {
  const [active, setActive] = useState(initial ?? tabs[0]?.id ?? "");
  const group = useId();
  const current = tabs.find((t) => t.id === active) ?? tabs[0];
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  const onKey = (e: React.KeyboardEvent, i: number) => {
    const delta = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    e.preventDefault();
    const j = (i + delta + tabs.length) % tabs.length;
    const tab = tabs[j];
    if (tab) {
      setActive(tab.id);
      refs.current[j]?.focus();
    }
  };

  if (!current) return null;
  return (
    <div className="code-tabs">
      <div className="code-tabs__list" role="tablist" aria-label="Setup steps">
        {tabs.map((t, i) => (
          <button
            key={t.id}
            ref={(el) => { refs.current[i] = el; }}
            role="tab"
            type="button"
            id={`${group}-tab-${t.id}`}
            aria-selected={t.id === current.id}
            aria-controls={`${group}-panel`}
            tabIndex={t.id === current.id ? 0 : -1}
            className="code-tabs__tab"
            onClick={() => setActive(t.id)}
            onKeyDown={(e) => onKey(e, i)}
          >
            {t.id === current.id && (
              <m.span layoutId={`${group}-underline`} className="code-tabs__underline" transition={spring.snappy} />
            )}
            <span className="code-tabs__num">{String(i + 1).padStart(2, "0")}</span> {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${group}-panel`} aria-labelledby={`${group}-tab-${current.id}`}>
        <CodeBlock code={current.code} language={current.language} title={current.title ?? current.label} />
      </div>
    </div>
  );
}
