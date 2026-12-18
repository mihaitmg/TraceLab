/** Recording-window bounds follow the editor's edits like breakpoints do. */
import { MAX_WINDOW_HIT, type RecordingWindow, type WindowBound } from "../api/contracts";
import { type LineEdit, remapLines } from "./breakpoints";

/** The window after an edit: bounds follow their lines; a bound whose line is deleted goes. */
export function remapWindow(
  w: RecordingWindow | null,
  edits: readonly LineEdit[],
  maxColumn: (line: number) => number,
): RecordingWindow | null {
  if (w === null) return null;
  const move = (b: WindowBound | null | undefined): WindowBound | null => {
    if (!b) return null;
    const [line] = remapLines([b.line], edits, maxColumn);
    return line === undefined ? null : { ...b, line };
  };
  const start = move(w.start);
  const stop = move(w.stop);
  return start || stop ? { start, stop } : null;
}

/** A persisted window, or null when the stored value is not one. */
export function normalizeWindow(value: unknown): RecordingWindow | null {
  if (typeof value !== "object" || value === null) return null;
  const read = (b: unknown): WindowBound | null => {
    if (typeof b !== "object" || b === null) return null;
    const { line, hit } = b as { line?: unknown; hit?: unknown };
    if (typeof line !== "number" || !Number.isInteger(line) || line < 1)
      return null;
    const count =
      typeof hit === "number" && Number.isInteger(hit) && hit >= 1 && hit <= MAX_WINDOW_HIT ? hit : 1;
    return { line, hit: count };
  };
  const { start, stop } = value as { start?: unknown; stop?: unknown };
  const window = { start: read(start), stop: read(stop) };
  return window.start || window.stop ? window : null;
}
