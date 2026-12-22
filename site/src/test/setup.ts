import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { MotionGlobalConfig } from "motion/react";
import { afterEach } from "vitest";

// Springs never run in jsdom: components jump straight to their end state.
MotionGlobalConfig.skipAnimations = true;

afterEach(() => {
  cleanup();
  localStorage.clear();
  window.location.hash = "";
});

// jsdom has neither: provide the minimum the components use.
if (!("matchMedia" in window)) {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) =>
      ({
        matches: false, media: query, onchange: null,
        addEventListener: () => undefined, removeEventListener: () => undefined, dispatchEvent: () => false,
      }) as unknown as MediaQueryList,
  });
}

class IO {
  readonly root = null;
  readonly rootMargin = "";
  readonly thresholds = [];
  observe() { return undefined; }
  unobserve() { return undefined; }
  disconnect() { return undefined; }
  takeRecords() { return []; }
}
if (!("IntersectionObserver" in window)) {
  Object.defineProperty(window, "IntersectionObserver", { writable: true, value: IO });
}

// jsdom does not implement scrolling.
if (!("scrollIntoView" in Element.prototype)) {
  Object.defineProperty(Element.prototype, "scrollIntoView", { writable: true, value: () => undefined });
}

// jsdom has no ResizeObserver, and its canvas logs "not implemented" on getContext: the
// dot field treats a missing 2D context as "draw nothing", which is what tests want.
class RO {
  observe() { return undefined; }
  unobserve() { return undefined; }
  disconnect() { return undefined; }
}
if (!("ResizeObserver" in window)) {
  Object.defineProperty(window, "ResizeObserver", { writable: true, value: RO });
}
Object.defineProperty(HTMLCanvasElement.prototype, "getContext", { writable: true, value: () => null });
