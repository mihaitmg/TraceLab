import { describe, expect, it } from "vitest";
import { heapSeries } from "../model/traceAnalytics";
import { heapStats, snapshot } from "../testing/fixtures";
import { costBarSvg, heapChartSvg } from "./svgCharts";

describe("heapChartSvg", () => {
  const series = heapSeries([
    snapshot(1, 2, { heap: heapStats({ live_bytes: 16, peak_bytes: 16 }) }),
    snapshot(2, 3, { heap: heapStats({ live_bytes: 1234, peak_bytes: 1234 }) }),
    snapshot(3, 4, { heap: heapStats({ live_bytes: 64, peak_bytes: 1234, leaked_bytes: 64 }) }),
  ]);

  it("is an accessible SVG with axis labels, a legend and the peak", () => {
    const svg = heapChartSvg(series);
    expect(svg.startsWith("<svg")).toBe(true);
    expect(svg).toContain('role="img"');
    expect(svg).toContain("<title>");
    expect(svg).toContain(">Step<");
    expect(svg).toContain(">Heap bytes<");
    expect(svg).toContain("Peak 1,234 B @ step 2");
    expect(svg).toContain("Leaked bytes");
    expect(svg).not.toContain("<script");
  });

  it("puts the peak dot on the live curve when a recorded stop held the peak", () => {
    expect(heapChartSvg(series)).toMatch(/<circle [^>]*cy="([\d.]+)"/);
    expect(heapChartSvg(series)).not.toContain("stroke-dasharray");
  });

  it("draws a peak no recorded stop held as a dashed level, not a dot above the curve", () => {
    const windowed = heapSeries([
      snapshot(40, 2, { heap: heapStats({ live_bytes: 16, peak_bytes: 4096 }) }),
      snapshot(41, 3, { heap: heapStats({ live_bytes: 32, peak_bytes: 4096 }) }),
    ]);
    const svg = heapChartSvg(windowed);
    expect(svg).not.toContain("<circle");
    expect(svg).toContain("stroke-dasharray");
    expect(svg).toContain("Peak 4,096 B, between recorded stops");
  });

  it("says so when nothing was allocated", () => {
    expect(heapChartSvg(heapSeries([snapshot(1, 1)]))).toContain("No heap activity recorded");
  });
});

describe("costBarSvg", () => {
  it("splits user and library instructions", () => {
    const svg = costBarSvg({ user: 60, library: 40 });
    expect(svg).toContain("Your code 60.0%");
    expect(svg).toContain("Library 40.0%");
  });
});
