import { m } from "motion/react";
import { useId } from "react";

/** The par line: a gradient stroke at par, and the ball resting just above it. */
export function Logo({ size = 28, withWord = true }: { size?: number; withWord?: boolean }) {
  // useId() can contain characters that break url(#…) references: keep [A-Za-z0-9_-]
  const id = `logo${useId().replace(/[^A-Za-z0-9_-]/g, "")}`;
  return (
    <span className="logo" style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
      <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
        <defs>
          {/* userSpaceOnUse: a horizontal line has a zero-height box, where bounding-box gradients do not render */}
          <linearGradient id={`${id}-g`} gradientUnits="userSpaceOnUse" x1="12" y1="0" x2="52" y2="0">
            <stop offset="0" stopColor="#7C5CFF" />
            <stop offset="0.55" stopColor="#E9479B" />
            <stop offset="1" stopColor="#FF8A3D" />
          </linearGradient>
        </defs>
        <rect width="64" height="64" rx="16" fill="var(--surface-3)" />
        <m.path
          d="M12 40 H52"
          stroke={`url(#${id}-g)`}
          strokeWidth="6"
          strokeLinecap="round"
          fill="none"
          initial={{ pathLength: 0 }}
          animate={{ pathLength: 1 }}
          transition={{ duration: 0.9, ease: [0.16, 1, 0.3, 1], delay: 0.15 }}
        />
        <m.circle
          cx="40"
          cy="24"
          r="7"
          fill="var(--ink)"
          initial={{ y: -14, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          transition={{ type: "spring", stiffness: 380, damping: 14, delay: 0.7 }}
        />
      </svg>
      {withWord && (
        <span style={{ fontFamily: "var(--font-display)", fontWeight: 800, fontSize: size * 0.72, letterSpacing: "-0.03em" }}>
          parline
        </span>
      )}
    </span>
  );
}
