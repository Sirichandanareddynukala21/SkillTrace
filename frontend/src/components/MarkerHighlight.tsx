import { motion } from "motion/react";
import { ease } from "../motion/tokens";

/** Marker-pen sweep behind its positioned parent. Place as the first child of a `relative` element. */
export function MarkerHighlight({ delay = 0 }: { delay?: number }) {
  return (
    <motion.span
      aria-hidden
      className="absolute inset-0 origin-left bg-marker"
      style={{ opacity: "var(--marker-alpha)" }}
      initial={{ scaleX: 0 }}
      animate={{ scaleX: 1 }}
      transition={{ duration: 0.3, ease: ease.standard, delay }}
    />
  );
}
