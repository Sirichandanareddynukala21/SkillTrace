import { motion, useReducedMotion } from "motion/react";
import { type RefObject, useEffect, useState } from "react";
import { traceEnds, tracePath } from "../lib/trace";
import { dur, ease } from "../motion/tokens";

type Props = {
  /** Positioned ancestor (`relative`) that the line is drawn inside. */
  containerRef: RefObject<HTMLElement | null>;
  fromRef: RefObject<HTMLElement | null>;
  toRef: RefObject<HTMLElement | null>;
  color?: string;
  delay?: number;
};

/** An ink line drawn from one element to another. Follows resize and scroll. */
export function TraceLine({ containerRef, fromRef, toRef, color = "var(--graphite)", delay = 0 }: Props) {
  const reduced = useReducedMotion();
  const [d, setD] = useState<string | null>(null);

  // Not a layout effect: the container is an ancestor, and its ref is attached after ours would run.
  useEffect(() => {
    const measure = () => {
      const box = containerRef.current?.getBoundingClientRect();
      const from = fromRef.current?.getBoundingClientRect();
      const to = toRef.current?.getBoundingClientRect();
      if (!box || !from || !to) return;
      const local = (r: DOMRect) => ({
        left: r.left - box.left,
        right: r.right - box.left,
        top: r.top - box.top,
        bottom: r.bottom - box.top,
      });
      const { start, end, axis } = traceEnds(local(from), local(to));
      setD(tracePath(start, end, axis));
    };
    measure();
    const observer = new ResizeObserver(measure);
    if (containerRef.current) observer.observe(containerRef.current);
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [containerRef, fromRef, toRef]);

  if (!d) return null;
  return (
    <svg aria-hidden className="pointer-events-none absolute inset-0 h-full w-full overflow-visible">
      <motion.path
        d={d}
        fill="none"
        stroke={color}
        strokeWidth={1.5}
        strokeLinecap="round"
        initial={{ pathLength: reduced ? 1 : 0, opacity: 0 }}
        animate={{ pathLength: 1, opacity: 1 }}
        transition={{ duration: reduced ? 0 : dur.trace, ease: ease.standard, delay: reduced ? 0 : delay }}
      />
    </svg>
  );
}
