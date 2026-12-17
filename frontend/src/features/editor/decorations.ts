/**
 * One pure builder per editor decoration layer. Each layer owns its Monaco visual channels
 * (Design D1 of M13), so no two concerns ever paint the same one:
 *
 * - whole-line backgrounds: execution < audit < safety < flash, stacked by `zIndex`;
 * - glyph lanes: Left = breakpoints, Center = diagnostics, Right = the execution arrow,
 *   all three reserved for the editor's lifetime so the gutter never changes width;
 * - the overview ruler: Full = execution, Right = audit, Left = safety, Center = breakpoints;
 * - the line-decoration strip: execution heat;
 * - text opacity (inline class): blocks with no recorded stop;
 * - injected text after the active line: its inline values.
 */
import * as monaco from "monaco-editor/editor/editor.api";
import type { EditorMarker } from "../audit/auditModel";
import type { SafetyMarker } from "../safety/memorySafety";
import type { LineReveal } from "../../session/editorStore";
import type { LineRange } from "./codeBlocks";
import type { HeatCell } from "./coverage";
import type { InlineValue } from "./inlineValues";
import { markdownText } from "./markdown";

export type Decorations = monaco.editor.IModelDeltaDecoration[];

const { Left, Center, Right } = monaco.editor.GlyphMarginLane;
const Ruler = monaco.editor.OverviewRulerLane;
const STICKY = monaco.editor.TrackedRangeStickiness.NeverGrowsWhenTypingAtEdges;

const Z_EXECUTION = 10;
const Z_AUDIT = 20;
const Z_SAFETY = 30;
const Z_FLASH = 40;

const lineRange = (line: number): monaco.IRange => ({ startLineNumber: line, startColumn: 1, endLineNumber: line, endColumn: 1 });
/** Whether `line` is a whole line number of a buffer with `lineCount` lines. */
export const inRange = (line: number | null, lineCount: number): line is number => line !== null && Number.isInteger(line) && line >= 1 && line <= lineCount;

export function executionLayer(active: number | null, previous: number | null, lineCount: number): Decorations {
  const out: Decorations = [];
  if (inRange(previous, lineCount) && previous !== active) {
    out.push({ range: lineRange(previous), options: { isWholeLine: true, className: "tl-prev-line", zIndex: Z_EXECUTION } });
  }
  if (inRange(active, lineCount)) {
    out.push({
      range: lineRange(active),
      options: {
        isWholeLine: true,
        className: "tl-active-line",
        glyphMarginClassName: "tl-active-glyph",
        glyphMargin: { position: Right },
        glyphMarginHoverMessage: { value: "Next statement to execute" },
        overviewRuler: { color: "#38bdf8", position: Ruler.Full },
        stickiness: STICKY,
        zIndex: Z_EXECUTION,
      },
    });
  }
  return out;
}

export function auditLayer(markers: readonly EditorMarker[], lineCount: number): Decorations {
  return markers
    .filter((m) => inRange(m.line, lineCount))
    .map((marker) => {
      const tone = marker.severity === "error" ? "error" : "warn";
      return {
        range: lineRange(marker.line),
        options: {
          isWholeLine: true,
          className: `tl-audit-${tone}-line`,
          glyphMarginClassName: `tl-audit-${tone}-glyph`,
          glyphMargin: { position: Center },
          glyphMarginHoverMessage: marker.messages.map((m) => ({ value: `**Valgrind** · ${markdownText(m)}` })),
          overviewRuler: { color: marker.severity === "error" ? "#f43f5e" : "#f59e0b", position: Ruler.Right },
          stickiness: STICKY,
          zIndex: Z_AUDIT,
        },
      };
    });
}

/** CSS class stem (`tl-safety-<tone>-line` / `-glyph`) and ruler colour per safety tone. */
const SAFETY_STYLE: Readonly<Record<SafetyMarker["tone"], { tone: string; ruler: string }>> = {
  error: { tone: "uaf", ruler: "#fb7185" },
  leak: { tone: "leak", ruler: "#fb923c" },
  warning: { tone: "oob", ruler: "#fbbf24" },
};

export function safetyLayer(markers: readonly SafetyMarker[], lineCount: number): Decorations {
  return markers
    .filter((m) => inRange(m.line, lineCount))
    .map((marker) => {
      const { tone, ruler } = SAFETY_STYLE[marker.tone];
      return {
        range: lineRange(marker.line),
        options: {
          isWholeLine: true,
          className: `tl-safety-${tone}-line`,
          glyphMarginClassName: `tl-safety-${tone}-glyph`,
          glyphMargin: { position: Center },
          glyphMarginHoverMessage: marker.messages.map((m) => ({ value: `**Memory safety** · ${markdownText(m)}` })),
          overviewRuler: { color: ruler, position: Ruler.Left },
          stickiness: STICKY,
          zIndex: Z_SAFETY,
        },
      };
    });
}

export function flashLayer(reveal: LineReveal | null, lineCount: number): Decorations {
  if (reveal === null || !inRange(reveal.line, lineCount)) return [];
  return [{ range: lineRange(reveal.line), options: { isWholeLine: true, className: `tl-flash-${reveal.tone}`, zIndex: Z_FLASH } }];
}

export function breakpointLayer(lines: readonly number[], activeLine: number | null, lineCount: number): Decorations {
  return lines
    .filter((line) => inRange(line, lineCount))
    .map((line) => ({
      range: lineRange(line),
      options: {
        glyphMarginClassName: line === activeLine ? "tl-bp-glyph tl-bp-glyph-current" : "tl-bp-glyph",
        glyphMargin: { position: Left },
        glyphMarginHoverMessage: { value: "Breakpoint · click to remove" },
        overviewRuler: { color: "#ef4444", position: Ruler.Center },
        stickiness: STICKY,
      },
    }));
}

/** The faint dot under the pointer on a line without a breakpoint. */
export function breakpointHintLayer(line: number | null, lines: readonly number[], lineCount: number): Decorations {
  if (!inRange(line, lineCount) || lines.includes(line)) return [];
  return [
    {
      range: lineRange(line),
      options: { glyphMarginClassName: "tl-bp-hint", glyphMargin: { position: Left }, glyphMarginHoverMessage: { value: "Click to add a breakpoint" } },
    },
  ];
}

/** Invisible glyphs that keep all three lanes rendered, so the gutter width never changes. */
export function laneReservationLayer(): Decorations {
  return [Left, Center, Right].map((position) => ({
    range: lineRange(1),
    options: { glyphMarginClassName: "tl-lane-reserve", glyphMargin: { position, persistLane: true } },
  }));
}

/** Heat (execution or allocations) as bars in the line-decoration strip, one per cell. */
export function heatLayer(cells: readonly HeatCell[], lineCount: number): Decorations {
  return cells
    .filter((h) => inRange(h.line, lineCount))
    .map((h) => ({ range: lineRange(h.line), options: { linesDecorationsClassName: `tl-heat-${String(h.level)}`, linesDecorationsTooltip: h.tooltip } }));
}

const UNREACHED_MESSAGE = "No recorded stop in this block. Calls made from library code, and every call in “over” mode, are not recorded.";

/** Dimmed text over each block with no recorded stop. */
export function unreachedLayer(ranges: readonly LineRange[], lineMaxColumn: (line: number) => number): Decorations {
  return ranges.map((range) => ({
    range: { startLineNumber: range.startLine, startColumn: 1, endLineNumber: range.endLine, endColumn: lineMaxColumn(range.endLine) },
    options: { inlineClassName: "tl-unreached", hoverMessage: { value: UNREACHED_MESSAGE } },
  }));
}

/** The active line's values, written after its last character. */
export function inlineValuesLayer(value: InlineValue | null, lineMaxColumn: (line: number) => number): Decorations {
  if (value === null) return [];
  const column = lineMaxColumn(value.line);
  return [
    {
      range: { startLineNumber: value.line, startColumn: column, endLineNumber: value.line, endColumn: column },
      options: {
        after: { content: `  ${value.text}`, inlineClassName: "tl-inline-values", cursorStops: monaco.editor.InjectedTextCursorStops.None },
        showIfCollapsed: true,
      },
    },
  ];
}
