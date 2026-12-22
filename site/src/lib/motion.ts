/**
 * Motion vocabulary: one set of springs and reveals, so every animation on the site moves
 * with the same physics. Only transform and opacity are animated (compositor-only).
 * Reduced motion is honoured globally by <MotionConfig reducedMotion="user"> in Providers.
 */
import { stagger as staggerBy, type Transition, type Variants } from "motion/react";

export const spring = {
  snappy: { type: "spring", stiffness: 500, damping: 32, mass: 0.8 },
  soft: { type: "spring", stiffness: 180, damping: 24 },
  bouncy: { type: "spring", stiffness: 380, damping: 18 },
} satisfies Record<string, Transition>;

export const ease = {
  outExpo: [0.16, 1, 0.3, 1] as const,
  inOut: [0.65, 0, 0.35, 1] as const,
};

export const duration = { micro: 0.12, small: 0.22, section: 0.42, hero: 0.9 };

/** Fade and rise into place; children stagger when the parent uses `stagger`. */
export const fadeUp: Variants = {
  hidden: { opacity: 0, y: 18 },
  show: { opacity: 1, y: 0, transition: { duration: duration.section * 1.4, ease: ease.outExpo } },
};

export const stagger = (step = 0.07, delay = 0): Variants => ({
  hidden: {},
  show: { transition: { delayChildren: staggerBy(step, { startDelay: delay }) } },
});

/** Props for a block that reveals once when it scrolls into view. */
export const reveal = {
  initial: "hidden",
  whileInView: "show",
  viewport: { once: true, margin: "0px 0px -12% 0px" },
} as const;
