export const STRIP_HEIGHT = 18;
const MAX_POINTS = 600;

/**
 * Downsample `values` to at most about `maxPoints` buckets, keeping each bucket's peak
 * (a one-step spike survives); `index` is the bucket's first position.
 */
export function peakBuckets(values: readonly number[], maxPoints: number): { index: number; value: number }[] {
  const stride = Math.max(1, Math.ceil(values.length / Math.max(1, maxPoints)));
  const buckets: { index: number; value: number }[] = [];
  for (let i = 0; i < values.length; i += stride) {
    let peak = values[i] ?? 0;
    for (let k = i + 1; k < Math.min(values.length, i + stride); k++) peak = Math.max(peak, values[k] ?? 0);
    buckets.push({ index: i, value: peak });
  }
  return buckets;
}

/**
 * SVG polygon points (viewBox 1000 x `height`) of an area over `values`, closed along the
 * baseline; `y` maps a value to its height. A single step spans the whole strip as a flat
 * band, like any recording whose value never changes.
 */
export function areaPoints(values: readonly number[], height: number, maxPoints: number, y: (value: number) => number): string {
  if (values.length === 1) {
    const top = y(values[0] ?? 0).toFixed(1);
    return `0,${String(height)} 0,${top} 1000,${top} 1000,${String(height)}`;
  }
  const width = Math.max(1, values.length - 1);
  const points = peakBuckets(values, maxPoints).map(({ index, value }) => `${((index / width) * 1000).toFixed(1)},${y(value).toFixed(1)}`);
  return `0,${String(height)} ${points.join(" ")} 1000,${String(height)}`;
}

/** SVG polygon points (viewBox 1000 x STRIP_HEIGHT) for the call depth of every step. */
export function depthProfile(depths: readonly number[], maxPoints = MAX_POINTS): string {
  if (depths.length === 0) return "";
  let maxDepth = 1;
  for (const depth of depths) maxDepth = Math.max(maxDepth, depth);
  return areaPoints(depths, STRIP_HEIGHT, maxPoints, (value) => STRIP_HEIGHT - (Math.max(0, value) / maxDepth) * (STRIP_HEIGHT - 2));
}
