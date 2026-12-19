import { describe, expect, it } from "vitest";
import { depthProfile, peakBuckets } from "./depthProfile";

describe("depthProfile", () => {
  it("is empty without frames", () => {
    expect(depthProfile([])).toBe("");
  });

  it("closes the polygon along the baseline and peaks at the deepest frame", () => {
    const points = depthProfile([1, 2, 4, 2]).split(" ");
    expect(points[0]).toBe("0,18");
    expect(points.at(-1)).toBe("1000,18");
    expect(points).toContain("666.7,2.0");
  });

  it("draws a one-step recording as a flat band across the strip", () => {
    expect(depthProfile([2])).toBe("0,18 0,2.0 1000,2.0 1000,18");
  });

  it("profiles recordings longer than the engine's argument limit", () => {
    const depths = Array.from({ length: 300_000 }, (_, i) => (i === 150_000 ? 7 : 1));
    const points = depthProfile(depths).split(" ");
    expect(points.some((p) => p.endsWith(",2.0"))).toBe(true);
  });

  it("downsamples long traces by keeping each bucket's peak", () => {
    const depths = Array.from({ length: 5000 }, (_, i) => (i === 2500 ? 9 : 1));
    const points = depthProfile(depths, 100).split(" ");
    expect(points.length).toBeLessThanOrEqual(102);
    expect(points.some((p) => p.endsWith(",2.0"))).toBe(true);
  });
});

describe("peakBuckets", () => {
  it("peakBuckets keeps the maximum of each bucket", () => {
    expect(peakBuckets([1, 5, 2, 2, 9, 0, 3], 3)).toEqual([
      { index: 0, value: 5 },
      { index: 3, value: 9 },
      { index: 6, value: 3 },
    ]);
    expect(peakBuckets([4, 2], 10)).toEqual([
      { index: 0, value: 4 },
      { index: 1, value: 2 },
    ]);
    expect(peakBuckets([], 10)).toEqual([]);
  });
});
