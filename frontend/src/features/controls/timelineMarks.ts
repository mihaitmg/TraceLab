/** Positions of recorded stops on the timeline strip (its SVG spans x = 0 … `width`). */
export function hitTicks(hits: readonly number[], frameCount: number, width = 1000): number[] {
  if (frameCount <= 0) return [];
  const span = Math.max(1, frameCount - 1);
  const xs = hits.map((index) => Math.round((index / span) * width));
  return [...new Set(xs)].sort((a, b) => a - b);
}
