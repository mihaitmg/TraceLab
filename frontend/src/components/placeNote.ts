/** Where a floating note goes next to its anchor, kept inside the viewport. */
const MARGIN = 8;
const GAP = 6;

export interface NotePosition {
  top: number;
  left: number;
}

/** Below the anchor when it fits, else above it; always inside the viewport. */
export function placeNote(anchor: DOMRect, note: { width: number; height: number }, viewport: { width: number; height: number }): NotePosition {
  const maxLeft = Math.max(MARGIN, viewport.width - note.width - MARGIN);
  const left = Math.min(maxLeft, Math.max(MARGIN, anchor.left + anchor.width / 2 - note.width / 2));
  const below = anchor.bottom + GAP;
  const above = anchor.top - GAP - note.height;
  const fitsBelow = below + note.height <= viewport.height - MARGIN;
  const top = fitsBelow || above < MARGIN ? Math.min(below, Math.max(MARGIN, viewport.height - note.height - MARGIN)) : above;
  return { top, left };
}
