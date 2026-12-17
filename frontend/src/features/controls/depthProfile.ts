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

/** SVG polygon points (viewBox 1000 x STRIP_HEIGHT) for the call depth of every step. */
export function depthProfile(depths: readonly number[], maxPoints = MAX_POINTS): string {
  if (depths.length === 0) return "";
  let maxDepth = 1;
  for (const depth of depths) maxDepth = Math.max(maxDepth, depth);
  const width = Math.max(1, depths.length - 1);
  const points = peakBuckets(depths, maxPoints).map(({ index, value }) => {
    const x = (index / width) * 1000;
    const y = STRIP_HEIGHT - (Math.max(0, value) / maxDepth) * (STRIP_HEIGHT - 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return `0,${String(STRIP_HEIGHT)} ${points.join(" ")} 1000,${String(STRIP_HEIGHT)}`;
}
