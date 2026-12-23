import { CornerDownLeft, Search } from "lucide-react";
import { m } from "motion/react";
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { grouped, rank, type Command, type Ranked } from "../lib/commands";
import { spring } from "../lib/motion";

/*
 * The palette itself, loaded on first open. A modal by hand (jsdom has no showModal): a
 * portal on <body>, role="dialog" + aria-modal, the page behind made inert by the host. The
 * input is a combobox over a listbox of grouped options; the active row is tracked with
 * aria-activedescendant, so focus never leaves the input.
 */

function Highlight({ text, hits }: { text: string; hits: number[] }): ReactNode {
  if (!hits.length) return text;
  const set = new Set(hits);
  const out: ReactNode[] = [];
  let run = "";
  let on = false;
  const flush = (i: number) => {
    if (!run) return;
    out.push(on ? <mark key={i}>{run}</mark> : run);
    run = "";
  };
  // by UTF-16 index, the same indexing rank() used (String.indexOf) to record the hits
  for (let i = 0; i < text.length; i++) {
    const hit = set.has(i);
    if (hit !== on) {
      flush(i);
      on = hit;
    }
    run += text.charAt(i);
  }
  flush(text.length);
  return out;
}

export interface DialogProps {
  commands: Command[];
  placeholder: string;
  /** Close; `then` runs once the dialog is gone and the page is interactive again. */
  onClose: (then?: () => void) => void;
}

export default function CommandPaletteDialog({ commands, placeholder, onClose }: DialogProps) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const ranked = useMemo(() => rank(commands, query), [commands, query]);
  const sections = useMemo(
    () => (query.trim() ? [{ group: "Best matches", items: ranked }] : grouped(ranked)),
    [ranked, query],
  );
  const flat: Ranked[] = useMemo(() => sections.flatMap((s) => s.items), [sections]);
  /** Where each group starts in the flat list (option ids and keyboard order use it). */
  const starts = useMemo(() => sections.map((_, si) => sections.slice(0, si).reduce((n, s) => n + s.items.length, 0)), [sections]);
  const current = Math.min(active, Math.max(0, flat.length - 1));
  const optId = (i: number) => `${uid}-opt-${i}`;

  useEffect(() => {
    inputRef.current?.focus();
  }, []);
  useEffect(() => {
    document.getElementById(optId(current))?.scrollIntoView({ block: "nearest" });
  });

  const runAt = (i: number) => {
    const r = flat[i];
    if (r) onClose(r.command.run);
  };

  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!flat.length) return;
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive((current + step + flat.length) % flat.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      runAt(current);
    } else if (e.key === "Escape") {
      e.preventDefault();
      if (query) {
        setQuery("");
        setActive(0);
      } else onClose();
    } else if (e.key === "Tab") {
      e.preventDefault(); // the input is the dialog's only stop: keep focus inside
    }
  };

  return createPortal(
    <div className="cmdk-root">
      <m.div
        className="cmdk-scrim"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        transition={{ duration: 0.16 }}
        onMouseDown={() => onClose()}
      />
      <m.div
        className="cmdk"
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${uid}-title`}
        initial={{ opacity: 0, scale: 0.96, y: -10 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.97, y: -6, transition: { duration: 0.12 } }}
        transition={spring.snappy}
      >
        <h2 id={`${uid}-title`} className="sr-only">Command palette</h2>
        <div className="cmdk__field">
          <Search size={18} aria-hidden="true" className="cmdk__icon" />
          <input
            ref={inputRef}
            className="cmdk__input"
            type="text"
            role="combobox"
            aria-expanded="true"
            aria-controls={`${uid}-list`}
            aria-autocomplete="list"
            aria-activedescendant={flat.length ? optId(current) : undefined}
            aria-label="Type a command or a section"
            placeholder={placeholder}
            autoComplete="off"
            spellCheck={false}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
            }}
            onKeyDown={onKey}
          />
          <kbd className="cmdk-kbd cmdk__esc" aria-hidden="true">esc</kbd>
        </div>

        <div className="cmdk__list" id={`${uid}-list`} role="listbox" aria-label="Commands">
          {flat.length === 0 && (
            <p className="cmdk__empty">
              No command matches “{query}”. Try <b>playground</b>, <b>theme</b> or <b>CI</b>.
            </p>
          )}
          {sections.map((s, si) => (
            <div key={s.group} role="group" aria-labelledby={`${uid}-g-${s.group}`} className="cmdk__group">
              <div id={`${uid}-g-${s.group}`} className="cmdk__group-label" aria-hidden="true">{s.group}</div>
              {s.items.map((r, j) => {
                const i = (starts[si] ?? 0) + j;
                const on = i === current;
                const Icon = r.command.icon;
                return (
                  <div
                    key={r.command.id}
                    id={optId(i)}
                    role="option"
                    aria-selected={on}
                    className={`cmdk__opt${on ? " is-active" : ""}`}
                    onMouseMove={() => {
                      if (!on) setActive(i);
                    }}
                    onMouseDown={(e) => e.preventDefault() /* keep focus in the input */}
                    onClick={() => runAt(i)}
                  >
                    {on && <m.span layoutId={`${uid}-pill`} className="cmdk__pill" transition={spring.snappy} />}
                    <span className="cmdk__opt-icon" aria-hidden="true"><Icon size={16} /></span>
                    <span className="cmdk__opt-label"><Highlight text={r.command.label} hits={r.hits} /></span>
                    {r.command.hint && <span className="cmdk__opt-hint">{r.command.hint}</span>}
                    {on && <CornerDownLeft size={14} aria-hidden="true" className="cmdk__enter" />}
                  </div>
                );
              })}
            </div>
          ))}
        </div>

        <div className="cmdk__foot" aria-hidden="true">
          <span><kbd className="cmdk-kbd">↑</kbd><kbd className="cmdk-kbd">↓</kbd> move</span>
          <span><kbd className="cmdk-kbd">↵</kbd> run</span>
          <span><kbd className="cmdk-kbd">esc</kbd> close</span>
        </div>
        <p className="sr-only" aria-live="polite">
          {flat.length === 0 ? "No commands match" : `${flat.length} command${flat.length === 1 ? "" : "s"}`}
        </p>
      </m.div>
    </div>,
    document.body,
  );
}
