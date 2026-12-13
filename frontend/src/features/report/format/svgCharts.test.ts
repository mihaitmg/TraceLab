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
