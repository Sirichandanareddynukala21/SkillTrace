export type Point = { x: number; y: number };
export type Box = { left: number; right: number; top: number; bottom: number };

/** Where a trace leaves `from` and enters `to`: sideways if `to` is to the right, else downwards. */
export function traceEnds(from: Box, to: Box): { start: Point; end: Point; axis: "x" | "y" } {
  if (to.left >= from.right) {
    return {
      start: { x: from.right, y: (from.top + from.bottom) / 2 },
      end: { x: to.left, y: (to.top + to.bottom) / 2 },
      axis: "x",
    };
  }
  return {
    start: { x: (from.left + from.right) / 2, y: from.bottom },
    end: { x: (to.left + to.right) / 2, y: to.top },
    axis: "y",
  };
}

/** SVG path for an S-curve that leaves and arrives along `axis`. */
export function tracePath(start: Point, end: Point, axis: "x" | "y"): string {
  if (axis === "x") {
    const mid = (start.x + end.x) / 2;
    return `M ${start.x} ${start.y} C ${mid} ${start.y}, ${mid} ${end.y}, ${end.x} ${end.y}`;
  }
  const mid = (start.y + end.y) / 2;
  return `M ${start.x} ${start.y} C ${start.x} ${mid}, ${end.x} ${mid}, ${end.x} ${end.y}`;
}
