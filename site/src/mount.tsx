import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";

/** Mount a page into #root. Both entry points share this, so they boot identically. */
export function mount(page: ReactNode): void {
  const el = document.getElementById("root");
  if (!el) throw new Error("#root is missing from the page");
  createRoot(el).render(<StrictMode>{page}</StrictMode>);
}
