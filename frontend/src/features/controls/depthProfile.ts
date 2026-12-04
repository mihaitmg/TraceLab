export const STRIP_HEIGHT = 18;
const MAX_POINTS = 600;

/** SVG polygon points (viewBox 1000 x STRIP_HEIGHT) for the call depth of every step. */
export function depthProfile(depths: readonly number[], maxPoints = MAX_POINTS): string {
  if (depths.length === 0) return "";
  const maxDepth = Math.max(1, ...depths);
  const stride = Math.max(1, Math.ceil(depths.length / maxPoints));
  const points: string[] = [];
  const width = Math.max(1, depths.length - 1);
  for (let i = 0; i < depths.length; i += stride) {
    let peak = 0;
    for (let k = i; k < Math.min(depths.length, i + stride); k++) peak = Math.max(peak, depths[k] ?? 0);
    const x = (i / width) * 1000;
    const y = STRIP_HEIGHT - (peak / maxDepth) * (STRIP_HEIGHT - 2);
    points.push(`${x.toFixed(1)},${y.toFixed(1)}`);
  }
  return `0,${String(STRIP_HEIGHT)} ${points.join(" ")} 1000,${String(STRIP_HEIGHT)}`;
}
