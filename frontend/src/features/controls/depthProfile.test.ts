import { describe, expect, it } from "vitest";
import { depthProfile } from "./depthProfile";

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

  it("downsamples long traces by keeping each bucket's peak", () => {
    const depths = Array.from({ length: 5000 }, (_, i) => (i === 2500 ? 9 : 1));
    const points = depthProfile(depths, 100).split(" ");
    expect(points.length).toBeLessThanOrEqual(102);
    expect(points.some((p) => p.endsWith(",2.0"))).toBe(true);
  });
});
