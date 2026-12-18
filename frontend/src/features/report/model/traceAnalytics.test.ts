import { describe, expect, it } from "vitest";
import { singleSourceMapper } from "../../../session/sourceFiles";
import { heapStats, snapshot } from "../testing/fixtures";
import { allocatorStats, heapSeries, recordedStopCoverage } from "./traceAnalytics";

const frames = [
  snapshot(1, 2, { heap: heapStats({ live_bytes: 16, peak_bytes: 16, total_allocs: 1, total_allocated_bytes: 16, live_blocks: 1 }) }),
  snapshot(2, 3, { heap: heapStats({ live_bytes: 48, peak_bytes: 48, total_allocs: 2, total_allocated_bytes: 48, live_blocks: 2 }) }),
  snapshot(3, 4, { heap: heapStats({ live_bytes: 32, peak_bytes: 48, leaked_bytes: 32, leaked_blocks: 1, total_allocs: 2, total_frees: 1, total_allocated_bytes: 48, total_freed_bytes: 16, live_blocks: 1 }) }),
];

describe("heapSeries", () => {
  it("keeps every step of a short trace with its peak and exit values", () => {
    const series = heapSeries(frames);
    expect(series.points).toEqual([
      { step: 1, line: 2, liveBytes: 16, leakedBytes: 0 },
      { step: 2, line: 3, liveBytes: 48, leakedBytes: 0 },
      { step: 3, line: 4, liveBytes: 32, leakedBytes: 32 },
    ]);
    expect(series.peak).toEqual({ step: 2, bytes: 48, atStop: true });
    expect(series.exitLiveBytes).toBe(32);
    expect(series.exitLeakedBytes).toBe(32);
    expect(series.downsampled).toBe(false);
  });

  it("downsamples a long trace to at most 600 points and keeps the one-step peak", () => {
    const long = Array.from({ length: 5000 }, (_, i) => snapshot(i + 1, 3, { heap: heapStats({ live_bytes: i === 3217 ? 9999 : 8, peak_bytes: i >= 3217 ? 9999 : 8 }) }));
    const series = heapSeries(long);
    expect(series.points.length).toBeLessThanOrEqual(600);
    expect(series.downsampled).toBe(true);
    expect(series.peak).toEqual({ step: 3218, bytes: 9999, atStop: true });
    expect(series.points.some((p) => p.step === 3218 && p.liveBytes === 9999)).toBe(true);
  });

  it("marks a peak no recorded stop held (before the window, or stepped over) as off the curve", () => {
    const windowed = [snapshot(40, 2, { heap: heapStats({ live_bytes: 16, peak_bytes: 4096 }) }), snapshot(41, 3, { heap: heapStats({ live_bytes: 32, peak_bytes: 4096 }) })];
    expect(heapSeries(windowed).peak).toEqual({ step: 40, bytes: 4096, atStop: false });
  });

  it("moves an off-curve peak onto a later recorded stop that holds the same bytes", () => {
    const windowed = [
      snapshot(40, 2, { heap: heapStats({ live_bytes: 16, peak_bytes: 4096 }) }),
      snapshot(41, 3, { heap: heapStats({ live_bytes: 4096, peak_bytes: 4096 }) }),
      snapshot(42, 4, { heap: heapStats({ live_bytes: 4096, peak_bytes: 4096 }) }),
    ];
    expect(heapSeries(windowed).peak).toEqual({ step: 41, bytes: 4096, atStop: true });
  });

  it("has no peak when no frame carries heap stats", () => {
    expect(heapSeries([snapshot(1, 1)]).peak).toBeNull();
  });
});

describe("allocatorStats", () => {
  it("reads the totals of the last stop and the largest tracked block", () => {
    const withNode = frames.map((f, i) =>
      i === 1
        ? {
            ...f,
            graph: {
              nodes: [{ id: "0x1", type: "struct", c_type: "struct n", label: "", status: "active" as const, fields: {}, is_active: true, is_freed: false, is_dangling: false, pointers: [], self_ref_order: [], freed_via: null, freed_by: null, allocation: { line: 3, function: "main", size: 32, step: 2 }, leak: null }],
              edges: [],
              logical_graph: null,
            },
          }
        : f,
    );
    const stats = allocatorStats(withNode, null);
    expect(stats).toMatchObject({ totalAllocs: 2, totalFrees: 1, totalBytes: 48, avgBlockBytes: 24, maxBlockBytes: 32, liveBlocksAtExit: 1, leakedBlocksAtExit: 1, leakCheck: "complete" });
  });

  it("does not invent a largest block from aggregates", () => {
    expect(allocatorStats(frames, null).maxBlockBytes).toBeNull();
  });
});

describe("recordedStopCoverage", () => {
  const code = "int main(void) {\n  int a = 1;\n  {\n  }\n  return a;\n}\n";
  const base = { code, file: "main.c", toBuffer: singleSourceMapper("main.c"), traceMode: "into" as const, window: null, partial: false };

  it("counts interior code lines of function bodies and the ones a stop reached", () => {
    const coverage = recordedStopCoverage({ ...base, frames: [snapshot(1, 2)] });
    expect(coverage).toMatchObject({ candidateLines: 2, hitLines: 1, percent: 50, untouched: [{ startLine: 5, endLine: 5 }], caveats: [] });
  });

  it("explains step-over mode, a recording window and a partial trace", () => {
    const coverage = recordedStopCoverage({ ...base, frames: [snapshot(1, 2)], traceMode: "over", window: { start: { line: 2, hit: 1 } }, partial: true });
    expect(coverage.caveats.join(" ")).toMatch(/step over/);
    expect(coverage.caveats.join(" ")).toMatch(/recording window/);
    expect(coverage.caveats).toHaveLength(3);
  });

  it("ignores stops in other files", () => {
    const coverage = recordedStopCoverage({ ...base, toBuffer: (f) => (f.endsWith("lib.c") ? "lib.c" : "main.c"), frames: [snapshot(1, 2, { source_file: "/x/lib.c" })] });
    expect(coverage.hitLines).toBe(0);
  });
});
