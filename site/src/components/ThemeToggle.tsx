import { Moon, Sun } from "lucide-react";
import { AnimatePresence, m } from "motion/react";
import { spring } from "../lib/motion";
import { applyTheme, type Theme } from "../lib/theme";
import { useTheme } from "../lib/useTheme";

export function ThemeToggle() {
  const theme = useTheme(); // the page's theme: the command palette can change it too
  const next: Theme = theme === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      className="icon-btn"
      onClick={() => applyTheme(next)}
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
    >
      <AnimatePresence initial={false} mode="popLayout">
        <m.span
          key={theme}
          initial={{ rotate: -90, scale: 0.5, opacity: 0 }}
          animate={{ rotate: 0, scale: 1, opacity: 1 }}
          exit={{ rotate: 90, scale: 0.5, opacity: 0 }}
          transition={spring.bouncy}
          style={{ display: "inline-flex" }}
        >
          {theme === "dark" ? <Moon size={18} aria-hidden="true" /> : <Sun size={18} aria-hidden="true" />}
        </m.span>
      </AnimatePresence>
    </button>
  );
}
