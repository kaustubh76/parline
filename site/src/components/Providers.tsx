import { domMax, LazyMotion, MotionConfig } from "motion/react";
import type { ReactNode } from "react";
import { MotionPauseProvider } from "../motion/MotionPause";
import { ToastProvider } from "./Toast";

/** Everything a page needs around it: motion features, reduced-motion policy, the page's
 * motion pause, toasts. */
export function Providers({ children }: { children: ReactNode }) {
  return (
    <LazyMotion features={domMax} strict>
      <MotionConfig reducedMotion="user">
        <MotionPauseProvider>
          <ToastProvider>{children}</ToastProvider>
        </MotionPauseProvider>
      </MotionConfig>
    </LazyMotion>
  );
}
