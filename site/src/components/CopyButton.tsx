import { Check, Copy } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { copyText } from "../lib/clipboard";
import { spring } from "../lib/motion";
import { useToast } from "./Toast";
import "./CopyButton.css";

interface Props {
  text: string;
  /** What is being copied, for the button's accessible name ("Copy install command"). */
  label?: string;
  /** Show a visible "Copy" text next to the icon. */
  showText?: boolean;
  className?: string;
}

export function CopyButton({ text, label = "code", showText = false, className }: Props) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const toast = useToast();

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const onClick = async () => {
    const ok = await copyText(text);
    if (!ok) {
      toast.show("Couldn't copy: select the text and press ⌘C / Ctrl+C", "error");
      return;
    }
    setCopied(true);
    toast.show(`Copied ${label}`, "success");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <button
      type="button"
      className={["copy-btn", copied ? "is-copied" : "", className].filter(Boolean).join(" ")}
      onClick={() => void onClick()}
      aria-label={copied ? `Copied ${label}` : `Copy ${label}`}
    >
      <span className="copy-btn__icon" aria-hidden="true">
        <AnimatePresence initial={false} mode="popLayout">
          <m.span
            key={copied ? "check" : "copy"}
            initial={{ scale: 0.4, opacity: 0, rotate: -30 }}
            animate={{ scale: 1, opacity: 1, rotate: 0 }}
            exit={{ scale: 0.4, opacity: 0, rotate: 30 }}
            transition={spring.bouncy}
            style={{ display: "inline-flex" }}
          >
            {copied ? <Check size={15} strokeWidth={2.5} /> : <Copy size={15} />}
          </m.span>
        </AnimatePresence>
      </span>
      {showText && <span>{copied ? "Copied" : "Copy"}</span>}
    </button>
  );
}
