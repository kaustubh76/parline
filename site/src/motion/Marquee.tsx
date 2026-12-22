import { m, useAnimationFrame, useInView, useMotionValue, useScroll, useSpring, useTransform, useVelocity } from "motion/react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useAmbient } from "./MotionPause";
import "./Marquee.css";

interface Props {
  children: ReactNode;
  /** Pixels per second at rest. Scrolling speeds it up and flips its direction. */
  speed?: number;
  /** How many times the items repeat inside one group (fills wide screens). */
  copies?: number;
  className?: string;
  /** Accessible name for the group; the repeats are hidden from assistive tech. */
  label: string;
}

const wrap = (min: number, max: number, v: number) => {
  const range = max - min;
  return ((((v - min) % range) + range) % range) + min;
};

/**
 * A ticker band that drifts on its own and answers the page's scroll: scroll down and it
 * runs faster, scroll up and it reverses. Hover holds it. It moves only while on screen,
 * and never with reduced motion or the page's motion pause (WCAG 2.2.2).
 */
export function Marquee({ children, speed = 36, copies = 2, className, label }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const groupRef = useRef<HTMLDivElement>(null);
  const inView = useInView(ref, { margin: "120px" });
  const ambient = useAmbient();
  const [hover, setHover] = useState(false);
  const x = useMotionValue(0);
  const width = useRef(0);
  const dir = useRef(1);
  const { scrollY } = useScroll();
  const velocity = useSpring(useVelocity(scrollY), { damping: 50, stiffness: 400 });
  const boost = useTransform(velocity, [-1500, 0, 1500], [-3, 0, 3], { clamp: false });

  useEffect(() => {
    const el = groupRef.current;
    if (!el) return;
    const measure = () => {
      width.current = el.offsetWidth;
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useAnimationFrame((_, delta) => {
    if (!ambient || !inView || hover || width.current === 0) return;
    const b = boost.get();
    if (b < -0.05) dir.current = -1;
    else if (b > 0.05) dir.current = 1;
    const step = dir.current * speed * (Math.min(delta, 64) / 1000) * (1 + Math.abs(b));
    x.set(wrap(-width.current, 0, x.get() - step));
  });

  // Only the very first set is read out; every repeat exists for the eye alone.
  const sets = (readable: boolean) =>
    Array.from({ length: copies }, (_, i) => (
      <div className="marquee__set" key={i} aria-hidden={readable && i === 0 ? undefined : true}>
        {children}
      </div>
    ));

  return (
    <div
      ref={ref}
      className={["marquee", className].filter(Boolean).join(" ")}
      onPointerEnter={() => setHover(true)}
      onPointerLeave={() => setHover(false)}
    >
      <m.div className="marquee__track" style={{ x }}>
        <div ref={groupRef} className="marquee__group" role="group" aria-label={label}>
          {sets(true)}
        </div>
        <div className="marquee__group" aria-hidden="true">
          {sets(false)}
        </div>
      </m.div>
    </div>
  );
}
