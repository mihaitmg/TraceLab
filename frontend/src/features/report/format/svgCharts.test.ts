import { describe, expect, it } from "vitest";
import { heapSeries } from "../model/traceAnalytics";
import { heapStats, snapshot } from "../testing/fixtures";
import { costBarSvg, heapChartSvg } from "./svgCharts";

/*
 * Layout geometry read back from the SVG. jsdom measures no text, so a text box is
 * estimated on the generous side (0.62 em per character, 0.66 em bold; ascent 1 em,
 * descent 0.3 em): a layout that clears these boxes clears the rendered glyphs.
 */
interface Box {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

const num = (el: Element, name: string) => Number(el.getAttribute(name) ?? 0);
const overlaps = (a: Box, b: Box) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;

function textBox(el: Element): Box {
  const size = Number(el.getAttribute("font-size") ?? 11);
  const width = el.textContent.length * size * (el.getAttribute("font-weight") === "600" ? 0.66 : 0.62);
  const x = num(el, "x");
  const y = num(el, "y");
  const anchor = el.getAttribute("text-anchor") ?? "start";
  const x0 = anchor === "end" ? x - width : anchor === "middle" ? x - width / 2 : x;
  return { x0, y0: y - size, x1: x0 + width, y1: y + size * 0.3 };
}

function layout(svg: string) {
  const root = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
  const [, , width, height] = (root.getAttribute("viewBox") ?? "").split(" ").map(Number);
  const texts = [...root.querySelectorAll("text")].filter((t) => !t.hasAttribute("transform"));
  const peak = texts.find((t) => t.textContent.startsWith("Peak "));
  const legendNames = new Set(["Live bytes", "Leaked bytes"]);
  const legendTexts = texts.filter((t) => legendNames.has(t.textContent));
  const legendRects = [...root.querySelectorAll("rect")].map((r) => ({ x0: num(r, "x"), y0: num(r, "y"), x1: num(r, "x") + num(r, "width"), y1: num(r, "y") + num(r, "height") }));
  // The grid lines span the plot: their extent is the plot's box.
  const grid = [...root.querySelectorAll('line[stroke="#e5e7eb"]')];
  const plot = {
    x0: Math.min(...grid.map((l) => num(l, "x1"))),
    x1: Math.max(...grid.map((l) => num(l, "x2"))),
    y0: Math.min(...grid.map((l) => num(l, "y1"))),
    y1: Math.max(...grid.map((l) => num(l, "y1"))),
  };
  // Every point the plotted shapes reach: paths, the peak dot (with its stroke) and the dashed level.
  const marks: Box[] = [];
  for (const path of root.querySelectorAll("path")) {
    for (const [, px, py] of (path.getAttribute("d") ?? "").matchAll(/(-?[\d.]+),(-?[\d.]+)/g)) marks.push({ x0: Number(px), y0: Number(py), x1: Number(px), y1: Number(py) });
  }
  const dot = root.querySelector("circle");
  if (dot) marks.push({ x0: num(dot, "cx") - num(dot, "r") - 1, y0: num(dot, "cy") - num(dot, "r") - 1, x1: num(dot, "cx") + num(dot, "r") + 1, y1: num(dot, "cy") + num(dot, "r") + 1 });
  for (const l of root.querySelectorAll("line[stroke-dasharray]")) marks.push({ x0: num(l, "x1"), y0: num(l, "y1") - 1, x1: num(l, "x2"), y1: num(l, "y2") + 1 });
  return {
    width: width ?? 0,
    height: height ?? 0,
    plot,
    peak: peak ? textBox(peak) : null,
    others: texts.filter((t) => t !== peak).map(textBox),
    legend: [...legendRects, ...legendTexts.map(textBox)],
    marks,
    all: [...texts.map(textBox), ...legendRects, ...marks],
  };
}

const rising = (count: number, peakAt: number, peakBytes: number, offset = 0) =>
  heapSeries(
    Array.from({ length: count }, (_, i) => {
      const bytes = i === peakAt ? peakBytes : Math.round((peakBytes * (i + 1)) / (count + 2));
      return snapshot(offset + i + 1, 2, { heap: heapStats({ live_bytes: bytes, peak_bytes: bytes, leaked_bytes: i === count - 1 ? Math.round(bytes / 3) : 0 }) });
    }),
  );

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

  const shapes = {
    "an early peak": rising(40, 0, 4096),
    "a middle peak": rising(40, 20, 4096),
    "a late peak rising into the legend's corner (AVL-style)": rising(400, 399, 123_456, 98_000),
    "a peak no recorded stop held (dashed level)": heapSeries([
      snapshot(40_000, 2, { heap: heapStats({ live_bytes: 16, peak_bytes: 9_876_543 }) }),
      snapshot(40_400, 3, { heap: heapStats({ live_bytes: 9_000_000, peak_bytes: 9_876_543 }) }),
    ]),
    "a single recorded stop (flat line at the maximum)": heapSeries([snapshot(7, 2, { heap: heapStats({ live_bytes: 2048, peak_bytes: 2048 }) })]),
  };

  for (const [name, shape] of Object.entries(shapes)) {
    describe(`with ${name}`, () => {
      const g = layout(heapChartSvg(shape));

      it("keeps the legend in a band above the plot that no plotted mark enters", () => {
        const legendBottom = Math.max(...g.legend.map((b) => b.y1));
        expect(g.legend.length).toBe(4);
        expect(legendBottom).toBeLessThan(g.plot.y0);
        for (const mark of g.marks) {
          expect(mark.y0).toBeGreaterThan(legendBottom);
          expect(mark.y1).toBeLessThanOrEqual(g.plot.y1 + 1);
          for (const item of g.legend) expect(overlaps(mark, item)).toBe(false);
        }
      });

      it("places the Peak label clear of the legend, the other labels, the plot edges and the curve", () => {
        const peak = g.peak!;
        expect(peak).not.toBeNull();
        for (const item of g.legend) expect(overlaps(peak, item)).toBe(false);
        for (const other of g.others) expect(overlaps(peak, other)).toBe(false);
        expect(peak.x0).toBeGreaterThanOrEqual(g.plot.x0);
        expect(peak.x1).toBeLessThanOrEqual(g.plot.x1);
        // The plotted marks all lie at or below the plot's top edge; the label sits wholly above them.
        expect(peak.y1).toBeLessThan(Math.min(...g.marks.map((m) => m.y0)));
        expect(peak.y0).toBeGreaterThan(Math.max(...g.legend.map((b) => b.y1)));
      });

      it("draws everything inside the viewBox, so a scaled PDF page clips nothing", () => {
        for (const box of g.all) {
          expect(box.x0).toBeGreaterThanOrEqual(0);
          expect(box.y0).toBeGreaterThanOrEqual(0);
          expect(box.x1).toBeLessThanOrEqual(g.width);
          expect(box.y1).toBeLessThanOrEqual(g.height);
        }
      });
    });
  }

  it("anchors the Peak label toward the plot's inside: start on the left half, end on the right", () => {
    const anchorOf = (svg: string) => /<text [^>]*text-anchor="(\w+)"[^>]*>Peak /.exec(svg)?.[1] ?? "start";
    expect(anchorOf(heapChartSvg(shapes["an early peak"]))).toBe("start");
    expect(anchorOf(heapChartSvg(shapes["a late peak rising into the legend's corner (AVL-style)"]))).toBe("end");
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
