import { describe, expect, it } from "vitest";
import type { TraceSection } from "../model/buildReport";
import { fullReport } from "../testing/reports";
import type { Block } from "./blockTypes";
import { traceBlocks } from "./sectionBlocks";

function traceWithPeak(peak: TraceSection["heap"]["peak"]): TraceSection {
  const trace = fullReport().trace;
  if (!trace) throw new Error("the full report has a trace section");
  return { ...trace, heap: { ...trace.heap, peak } };
}

function peakRow(blocks: Block[]): string | undefined {
  const rows = blocks.flatMap((b) => (b.kind === "table" ? b.rows : []));
  return rows.find((r) => r[0] === "Peak tracked heap")?.[1];
}

function figureSteps(blocks: Block[]): string[] {
  const figure = blocks.find((b): b is Extract<Block, { kind: "figure" }> => b.kind === "figure");
  return (figure?.data.rows ?? []).map((r) => r[0] ?? "");
}

describe("traceBlocks peak", () => {
  it("names the stop of a peak a recorded stop held", () => {
    const trace = traceWithPeak({ step: 1, bytes: 4096, atStop: true });
    expect(peakRow(traceBlocks(trace))).toBe("4,096 B at step 1");
  });

  it("says a peak no recorded stop held came between stops, as the chart does", () => {
    const trace = traceWithPeak({ step: 1, bytes: 4096, atStop: false });
    expect(peakRow(traceBlocks(trace))).toBe("4,096 B (between recorded stops)");
  });

  it("never forces an off-curve peak's step into the heap data table", () => {
    const base = traceWithPeak(null);
    const points = Array.from({ length: 40 }, (_, i) => ({ step: i + 1, line: 3, liveBytes: 8, leakedBytes: 0 }));
    const offCurve = { ...base, heap: { ...base.heap, points, peak: { step: 2, bytes: 4096, atStop: false } } };
    expect(figureSteps(traceBlocks(offCurve))).not.toContain("2");
    const onCurve = { ...base, heap: { ...base.heap, points, peak: { step: 2, bytes: 8, atStop: true } } };
    expect(figureSteps(traceBlocks(onCurve))).toContain("2");
  });
});
