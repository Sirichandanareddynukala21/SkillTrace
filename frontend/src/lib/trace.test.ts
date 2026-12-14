import { expect, test } from "vitest";
import { traceEnds, tracePath } from "./trace";

const answer = { left: 0, right: 100, top: 0, bottom: 20 };

test("trace runs sideways to evidence on the right", () => {
  const { start, end, axis } = traceEnds(answer, { left: 200, right: 300, top: 40, bottom: 60 });
  expect([start, end, axis]).toEqual([{ x: 100, y: 10 }, { x: 200, y: 50 }, "x"]);
  expect(tracePath(start, end, axis)).toBe("M 100 10 C 150 10, 150 50, 200 50");
});

test("trace runs downwards when the layout is stacked", () => {
  const { start, end, axis } = traceEnds(answer, { left: 20, right: 60, top: 80, bottom: 100 });
  expect([start, end, axis]).toEqual([{ x: 50, y: 20 }, { x: 40, y: 80 }, "y"]);
  expect(tracePath(start, end, axis)).toBe("M 50 20 C 50 50, 40 50, 40 80");
});
