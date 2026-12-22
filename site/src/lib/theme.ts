import { loadState, saveState } from "./storage";

export type Theme = "dark" | "light";

const isTheme = (v: unknown): v is Theme => v === "dark" || v === "light";

/** Saved choice, else the OS preference, else dark (the brand default). */
export function initialTheme(): Theme {
  const saved = loadState("theme", 1, isTheme);
  if (saved) return saved;
  if (typeof window !== "undefined" && window.matchMedia("(prefers-color-scheme: light)").matches) return "light";
  return "dark";
}

export function applyTheme(theme: Theme, persist = true): void {
  document.documentElement.dataset.theme = theme;
  if (persist) saveState("theme", 1, theme);
}
