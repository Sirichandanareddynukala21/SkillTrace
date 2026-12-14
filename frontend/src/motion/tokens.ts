// Motion tokens (seconds, as Motion expects).
export const dur = { micro: 0.12, base: 0.22, emphasis: 0.42, trace: 0.7 } as const;

export const ease = {
  standard: [0.2, 0, 0, 1],
  exit: [0.3, 0, 1, 1],
} as const;

export const spring = {
  layout: { type: "spring", stiffness: 380, damping: 32 },
} as const;

/** Delay between items in a sequence; stagger at most `maxStagger` items. */
export const stagger = 0.06;
export const maxStagger = 6;
