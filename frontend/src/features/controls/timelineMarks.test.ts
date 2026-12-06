import { describe, expect, it } from "vitest";
import { hitTicks } from "./timelineMarks";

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
