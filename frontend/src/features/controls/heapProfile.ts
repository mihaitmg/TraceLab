/**
 * The heap usage track under the call-depth strip: tracked live bytes per step as an
 * area, with the leaked bytes (which are still allocated, so part of the live bytes) as
 * a second area drawn from the same baseline. Same x-scale and peak-preserving
 * downsampling as the depth strip.
 */
import type { HeapStats } from "../../api/contracts";
import { areaPoints } from "./depthProfile";

export const HEAP_STRIP_HEIGHT = 12;
const MAX_POINTS = 600;

export interface HeapProfile {
  /** SVG polygon points (viewBox 1000 x HEAP_STRIP_HEIGHT) of the live bytes. */
  live: string;
  /** SVG polygon points of the leaked bytes, on the same scale. */
  leaked: string;
  peakBytes: number;
}

function area(values: readonly number[], peak: number, maxPoints: number): string {
  return areaPoints(values, HEAP_STRIP_HEIGHT, maxPoints, (value) => HEAP_STRIP_HEIGHT - (value / peak) * (HEAP_STRIP_HEIGHT - 1));
}

/** The track of a recording, or `null` when it carries no heap stats or never allocated. */
export function heapProfile(stats: readonly (HeapStats | null)[], maxPoints = MAX_POINTS): HeapProfile | null {
  const live = stats.map((s) => s?.live_bytes ?? 0);
  const leaked = stats.map((s) => s?.leaked_bytes ?? 0);
  // A loop, not a spread: a long recording exceeds the engine's argument limit.
  let peak = 0;
  for (const [i, s] of stats.entries()) peak = Math.max(peak, live[i] ?? 0, s?.peak_bytes ?? 0);
  if (peak === 0) return null;
  return { live: area(live, peak, maxPoints), leaked: area(leaked, peak, maxPoints), peakBytes: peak };
}
