import { describe, expect, it } from "vitest";
import type { MemoryWarning } from "../../api/contracts";
import { hitTicks, leakSteps } from "./timelineMarks";

describe("hitTicks", () => {
  it("places hits on the timeline's 0-1000 scale", () => {
    expect(hitTicks([0, 1, 9], 10)).toEqual([0, 111, 1000]);
  });

  it("draws one tick per position", () => {
    expect(hitTicks([4, 4], 10)).toEqual([444]);
    expect(hitTicks([0, 1, 2], 2000)).toEqual([0, 1]);
  });

  it("handles one-frame and empty recordings", () => {
    expect(hitTicks([0], 1)).toEqual([0]);
    expect(hitTicks([], 0)).toEqual([]);
  });

  it("scales to another width", () => {
    expect(hitTicks([5], 11, 100)).toEqual([50]);
  });
});

describe("leakSteps", () => {
  const warning = (kind: MemoryWarning["kind"]) => ({ kind }) as MemoryWarning;

  it("leakSteps finds frames with leak warnings", () => {
    const frames = [{ memory_warnings: [] }, { memory_warnings: [warning("out_of_bounds")] }, { memory_warnings: [warning("use_after_free"), warning("leak")] }, { memory_warnings: [warning("leak")] }];
    expect(leakSteps(frames)).toEqual([2, 3]);
  });

  it("tolerates frames recorded without warnings", () => {
    expect(leakSteps([{} as { memory_warnings: MemoryWarning[] }])).toEqual([]);
  });
});
