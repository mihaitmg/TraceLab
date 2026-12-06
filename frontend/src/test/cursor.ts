/** The caret marker used in editor-position tests. */
export const CARET = "‸";

/**
 * Removes the single `‸` marker from `source` and reports its 1-based Monaco position: lines
 * split at `\n`, columns count UTF-16 code units.
 */
export function withCursor(source: string): { code: string; line: number; column: number } {
  const offset = source.indexOf(CARET);
  if (offset < 0 || source.includes(CARET, offset + 1)) {
    throw new Error(`withCursor needs exactly one ${CARET} marker`);
  }
  const before = source.slice(0, offset);
  const lineStart = before.lastIndexOf("\n") + 1;
  return {
    code: before + source.slice(offset + CARET.length),
    line: before.split("\n").length,
    column: offset - lineStart + 1,
  };
}
