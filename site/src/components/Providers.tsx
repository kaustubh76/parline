import { domMax, LazyMotion, MotionConfig } from "motion/react";
import type { ReactNode } from "react";
import { ToastProvider } from "./Toast";

/** Everything a page needs around it: motion features, reduced-motion policy, toasts. */
export function Providers({ children }: { children: ReactNode }) {
  return (
    <LazyMotion features={domMax} strict>
      <MotionConfig reducedMotion="user">
        <ToastProvider>{children}</ToastProvider>
      </MotionConfig>
    </LazyMotion>
  );
}
