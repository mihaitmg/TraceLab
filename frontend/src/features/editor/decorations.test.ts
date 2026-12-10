import * as monaco from "monaco-editor/editor/editor.api";
import { describe, expect, it } from "vitest";
import { auditLayer, breakpointHintLayer, breakpointLayer, executionLayer, flashLayer, heatLayer, inlineValuesLayer, laneReservationLayer, safetyLayer, unreachedLayer } from "./decorations";

/** The Monaco visual channels one decoration paints (the ownership contract of Design D1). */
function channels(d: monaco.editor.IModelDeltaDecoration): string[] {
  const o = d.options;
  const out: string[] = [];
  if (o.className || o.isWholeLine) out.push("background");
  if (o.glyphMarginClassName) out.push(`glyph:${String(o.glyphMargin?.position)}`);
  if (o.linesDecorationsClassName) out.push("lineBar");
  if (o.inlineClassName) out.push("text");
  if (o.after || o.before) out.push("injected");
  if (o.overviewRuler) out.push(`ruler:${String(o.overviewRuler.position)}`);
  return out.sort();
}

const { Left, Center, Right } = monaco.editor.GlyphMarginLane;
const R = monaco.editor.OverviewRulerLane;

describe("heat layer", () => {
  it("heatLayer uses each cell's tooltip", () => {
    const [cell, ...rest] = heatLayer(
      [
        { line: 2, level: 3, tooltip: "Line 2 · 3 allocs · 48 B allocated" },
        { line: 99, level: 1, tooltip: "off the buffer" },
      ],
      10,
    );
    expect(rest).toEqual([]);
    expect(cell!.options.linesDecorationsClassName).toBe("tl-heat-3");
    expect(cell!.options.linesDecorationsTooltip).toBe("Line 2 · 3 allocs · 48 B allocated");
  });
});

describe("safety layer tones", () => {
  it("safetyLayer maps leak markers to tl-safety-leak classes", () => {
    const [leak, uaf, oob] = safetyLayer(
      [
        { line: 2, tone: "leak", messages: ["Memory leak: chain"] },
        { line: 3, tone: "error", messages: ["x"] },
        { line: 4, tone: "warning", messages: ["y"] },
      ],
      10,
    );
    expect(leak!.options.className).toBe("tl-safety-leak-line");
    expect(leak!.options.glyphMarginClassName).toBe("tl-safety-leak-glyph");
    expect(leak!.options.overviewRuler?.color).toBe("#fb923c");
    expect(uaf!.options.className).toBe("tl-safety-uaf-line");
    expect(oob!.options.className).toBe("tl-safety-oob-line");
  });
});

describe("decoration layers", () => {
  it("execution owns background, the right lane and the full ruler", () => {
    expect(channels(executionLayer(4, null, 10)[0]!)).toEqual(["background", `glyph:${String(Right)}`, `ruler:${String(R.Full)}`].sort());
  });

  it("draws the previous line faintly, never on the active line", () => {
    expect(executionLayer(4, 2, 10).map((d) => d.options.className)).toEqual(["tl-prev-line", "tl-active-line"]);
    expect(executionLayer(4, 4, 10).map((d) => d.options.className)).toEqual(["tl-active-line"]);
  });

  it("audit and safety own the centre lane", () => {
    expect(channels(auditLayer([{ line: 2, severity: "error", messages: ["x"] }], 10)[0]!)).toContain(`glyph:${String(Center)}`);
    expect(channels(safetyLayer([{ line: 2, tone: "error", messages: ["x"] }], 10)[0]!)).toContain(`glyph:${String(Center)}`);
  });

  it("breakpoints own the left lane and the centre ruler, never a background", () => {
    const [bp] = breakpointLayer([3], 3, 10);
    expect(channels(bp!)).toEqual([`glyph:${String(Left)}`, `ruler:${String(R.Center)}`].sort());
    expect(bp!.options.glyphMarginClassName).toBe("tl-bp-glyph tl-bp-glyph-current");
    expect(breakpointLayer([3], 4, 10)[0]!.options.glyphMarginClassName).toBe("tl-bp-glyph");
    expect(channels(breakpointHintLayer(5, [3], 10)[0]!)).toEqual([`glyph:${String(Left)}`]);
    expect(breakpointHintLayer(3, [3], 10)).toEqual([]);
    expect(breakpointHintLayer(null, [3], 10)).toEqual([]);
  });

  it("reserves all three lanes persistently", () => {
    expect(laneReservationLayer().map((d) => [d.options.glyphMargin?.position, d.options.glyphMargin?.persistLane])).toEqual([
      [Left, true],
      [Center, true],
      [Right, true],
    ]);
  });

  it("stacks backgrounds flash > safety > audit > execution and drops out-of-range lines", () => {
    expect(executionLayer(4, null, 10)[0]!.options.zIndex).toBe(10);
    expect(auditLayer([{ line: 2, severity: "warning", messages: [] }], 10)[0]!.options.zIndex).toBe(20);
    expect(safetyLayer([{ line: 2, tone: "warning", messages: [] }], 10)[0]!.options.zIndex).toBe(30);
    expect(flashLayer({ line: 2, tone: "info", nonce: 1 }, 10)[0]!.options.zIndex).toBe(40);
    expect(breakpointLayer([11], null, 10)).toEqual([]);
    expect(executionLayer(11, 12, 10)).toEqual([]);
    expect(auditLayer([{ line: 0, severity: "error", messages: [] }], 10)).toEqual([]);
    expect(flashLayer({ line: 11, tone: "info", nonce: 1 }, 10)).toEqual([]);
    expect(flashLayer(null, 10)).toEqual([]);
  });

  it("keeps the existing tones and hover messages", () => {
    const [audit] = auditLayer([{ line: 2, severity: "warning", messages: ["leak (x)"] }], 10);
    expect(audit!.options).toMatchObject({ className: "tl-audit-warn-line", glyphMarginClassName: "tl-audit-warn-glyph", glyphMarginHoverMessage: [{ value: "**Valgrind** · leak \\(x\\)" }] });
    const [safety] = safetyLayer([{ line: 2, tone: "error", messages: ["freed"] }], 10);
    expect(safety!.options).toMatchObject({ className: "tl-safety-uaf-line", glyphMarginClassName: "tl-safety-uaf-glyph" });
    expect(flashLayer({ line: 2, tone: "error", nonce: 1 }, 10)[0]!.options.className).toBe("tl-flash-error");
  });

  it("draws heat only in the line-decoration strip", () => {
    const [heat] = heatLayer([{ line: 2, level: 3, tooltip: "Line 2 · 1 stop so far · 1 in the recording" }], 10);
    expect(channels(heat!)).toEqual(["lineBar"]);
    expect(heat!.options).toMatchObject({ linesDecorationsClassName: "tl-heat-3", linesDecorationsTooltip: "Line 2 · 1 stop so far · 1 in the recording" });
    expect(heatLayer([{ line: 11, level: 3, tooltip: "" }], 10)).toEqual([]);
  });

  it("dims unreached blocks through text opacity only", () => {
    const [dim] = unreachedLayer([{ startLine: 2, endLine: 4 }], () => 20);
    expect(channels(dim!)).toEqual(["text"]);
    expect(dim!.range).toEqual({ startLineNumber: 2, startColumn: 1, endLineNumber: 4, endColumn: 20 });
    expect(dim!.options.inlineClassName).toBe("tl-unreached");
    expect(JSON.stringify(dim!.options.hoverMessage)).toContain("No recorded stop in this block");
  });

  it("writes inline values as injected text after the line, nothing else", () => {
    const [value] = inlineValuesLayer({ line: 3, text: "i = 1" }, () => 12);
    expect(channels(value!)).toEqual(["injected"]);
    expect(value!.range).toEqual({ startLineNumber: 3, startColumn: 12, endLineNumber: 3, endColumn: 12 });
    expect(value!.options.after).toMatchObject({ content: "  i = 1", inlineClassName: "tl-inline-values" });
    expect(value!.options.showIfCollapsed).toBe(true);
    expect(inlineValuesLayer(null, () => 12)).toEqual([]);
  });
});
