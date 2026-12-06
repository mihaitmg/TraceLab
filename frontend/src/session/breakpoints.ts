/** Pure breakpoint list operations: `(file, line)` locations, kept deduplicated and sorted. */
import type { FrameMatcher } from "./navigation";
import type { FileMapper, SourceLocation } from "./sourceFiles";

const isLine = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value >= 1;

/** Valid 1-based lines (at most `lineCount` when given), deduplicated, ascending. */
export function normalizeLines(lines: readonly unknown[], lineCount?: number): number[] {
  const valid = lines.filter((line): line is number => isLine(line) && (lineCount === undefined || line <= lineCount));
  return [...new Set(valid)].sort((a, b) => a - b);
}

function compare(a: SourceLocation, b: SourceLocation): number {
  return a.file === b.file ? a.line - b.line : a.file < b.file ? -1 : 1;
}

/** Breakpoints read back from storage: anything that is not a `{ file, line }` is dropped. */
export function normalizeBreakpoints(raw: unknown): SourceLocation[] {
  if (!Array.isArray(raw)) return [];
  const seen = new Set<string>();
  const out: SourceLocation[] = [];
  for (const item of raw as unknown[]) {
    if (typeof item !== "object" || item === null) continue;
    const { file, line } = item as { file?: unknown; line?: unknown };
    if (typeof file !== "string" || file === "" || !isLine(line)) continue;
    const key = `${file}\u0000${String(line)}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ file, line });
  }
  return out.sort(compare);
}

export function toggleLine(lines: readonly number[], line: number): number[] {
  return lines.includes(line) ? lines.filter((l) => l !== line) : normalizeLines([...lines, line]);
}

export function linesInFile(bps: readonly SourceLocation[], file: string): number[] {
  return normalizeLines(bps.filter((bp) => bp.file === file).map((bp) => bp.line));
}

/** `bps` with the lines of `file` replaced by `lines`. */
export function withLines(bps: readonly SourceLocation[], file: string, lines: readonly number[]): SourceLocation[] {
  const others = bps.filter((bp) => bp.file !== file);
  return [...others, ...normalizeLines(lines).map((line) => ({ file, line }))].sort(compare);
}

export function toggleLocation(bps: readonly SourceLocation[], loc: SourceLocation): SourceLocation[] {
  return withLines(bps, loc.file, toggleLine(linesInFile(bps, loc.file), loc.line));
}

/** A matcher for recorded stops at any of `locs`, with recorded files mapped to buffers. */
export function matchLocations(locs: readonly SourceLocation[], toBuffer: FileMapper): FrameMatcher {
  const keys = new Set(locs.map((loc) => `${loc.file}\u0000${String(loc.line)}`));
  return (frame) => keys.has(`${toBuffer(frame.source_file)}\u0000${String(frame.line)}`);
}

/** One replacement of a content change, in the coordinates of the document before it. */
export interface LineEdit {
  range: { startLineNumber: number; startColumn: number; endLineNumber: number; endColumn: number };
  text: string;
}

const lineBreaks = (text: string): number => text.match(/\r\n|\r|\n/g)?.length ?? 0;

/**
 * Where `line` lands after `edit`, or `null` when its line was deleted. A line keeps its
 * identity through the text that survives: its prefix (before the edit) or else its
 * suffix (after the edit); a line whose content is entirely replaced or removed together
 * with a line break is gone.
 */
function mapLine(line: number, edit: LineEdit, maxColumn: (line: number) => number): number | null {
  const { startLineNumber: start, startColumn, endLineNumber: end, endColumn } = edit.range;
  const breaks = lineBreaks(edit.text);
  if (line < start) return line;
  if (line > end) return line + breaks - (end - start);
  const prefixSurvives = startColumn > 1;
  const suffixSurvives = endColumn < maxColumn(end);
  if (start === end) return prefixSurvives || !suffixSurvives ? line : line + breaks;
  if (line === start) return prefixSurvives ? start : null;
  if (line === end) return suffixSurvives ? start + breaks : null;
  return null;
}

/**
 * Breakpoint lines after one content change: they follow their statements, and the
 * breakpoint of a deleted line disappears. `maxColumn` answers for the document before
 * the change; the edits must not overlap (Monaco's never do).
 */
export function remapLines(lines: readonly number[], edits: readonly LineEdit[], maxColumn: (line: number) => number): number[] {
  const descending = [...edits].sort((a, b) => b.range.startLineNumber - a.range.startLineNumber || b.range.startColumn - a.range.startColumn);
  let current: number[] = [...lines];
  for (const edit of descending) {
    current = current.map((line) => mapLine(line, edit, maxColumn)).filter((line): line is number => line !== null);
  }
  return normalizeLines(current);
}
