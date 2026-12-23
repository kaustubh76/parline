import { useSyncExternalStore } from "react";
import type { Theme } from "./theme";

/** The theme as the page has it (html[data-theme]), shared by every control that shows or
 * changes it: the toggle, the command palette. Whoever calls applyTheme(), all of them follow. */
const subscribe = (onChange: () => void) => {
  const mo = new MutationObserver(onChange);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => mo.disconnect();
};
const current = (): Theme => (document.documentElement.dataset.theme === "light" ? "light" : "dark");

export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, current, () => "dark");
}
