import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { Providers } from "./components/Providers";
import { applyTheme, initialTheme } from "./lib/theme";
import "./styles/base.css";

/** Mount a page into #root. Every entry point shares this, so they boot identically. */
export function mount(page: ReactNode): void {
  const el = document.getElementById("root");
  if (!el) throw new Error("#root is missing from the page");
  // The inline head script already set the theme before first paint; this covers pages
  // opened without it (tests, the kitchen sink) and never overrides a saved choice.
  if (!document.documentElement.dataset.theme) applyTheme(initialTheme(), false);
  createRoot(el).render(
    <StrictMode>
      <Providers>{page}</Providers>
    </StrictMode>,
  );
}
