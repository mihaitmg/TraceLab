/**
 * Static SVG figures for the HTML / PDF report. A printed page has no hover layer, so
 * every figure carries a legend and direct labels, and the report prints the same data
 * as a table. Colours: the first two categorical slots of the dataviz reference palette
 * (validated pair on a white surface); text stays in text ink.
 */
import { formatBytes, formatCount } from "../../audit/auditModel";
import type { HeapSeries } from "../model/traceAnalytics";
import { escapeHtml } from "./escape";

export const LIVE_COLOR = "#257de0";
export const LEAK_COLOR = "#f47230";
const LIBRARY_COLOR = "#9ca3af";
const INK = "#1f2937";
const MUTED = "#6b7280";
const GRID = "#e5e7eb";

const text = (x: number, y: number, body: string, attrs = "") =>
  `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" ${attrs}>${escapeHtml(body)}</text>`;

function open(width: number, height: number, title: string): string {
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${String(width)} ${String(height)}" width="100%" role="img" font-family="system-ui, sans-serif" font-size="11" fill="${INK}"><title>${escapeHtml(title)}</title>`;
}

/** Live and leaked heap bytes over the recorded steps, with the peak marked. */
export function heapChartSvg(series: HeapSeries, opts: { width?: number; height?: number } = {}): string {
  const width = opts.width ?? 720;
  const height = opts.height ?? 240;
  const title = "Tracked heap bytes over the recorded steps";
  if (series.points.length === 0 || series.peak === null) {
    return `${open(width, 60, title)}${text(width / 2, 34, "No heap activity recorded", `text-anchor="middle" fill="${MUTED}"`)}</svg>`;
  }
  const m = { left: 64, right: 16, top: 28, bottom: 36 };
  const plotW = width - m.left - m.right;
  const plotH = height - m.top - m.bottom;
  const first = series.points[0]?.step ?? 0;
  const last = series.points.at(-1)?.step ?? first;
  const span = Math.max(1, last - first);
  const maxY = Math.max(1, series.peak.bytes, ...series.points.map((p) => p.liveBytes));
  const x = (step: number) => m.left + ((step - first) / span) * plotW;
  const y = (bytes: number) => m.top + plotH - (bytes / maxY) * plotH;
  const base = y(0);

  // A single stop is drawn as a flat line across the plot.
  const single = series.points.length === 1 ? series.points[0] : undefined;
  const coords = (value: (p: HeapSeries["points"][number]) => number): [number, number][] =>
    single ? [[m.left, y(value(single))], [m.left + plotW, y(value(single))]] : series.points.map((p) => [x(p.step), y(value(p))]);
  const area = (value: (p: HeapSeries["points"][number]) => number) => {
    const pts = coords(value);
    const line = pts.map(([px, py]) => `${px.toFixed(1)},${py.toFixed(1)}`).join(" L");
    const start = pts[0]?.[0] ?? m.left;
    const end = pts.at(-1)?.[0] ?? m.left + plotW;
    return { fill: `M${start.toFixed(1)},${base.toFixed(1)} L${line} L${end.toFixed(1)},${base.toFixed(1)} Z`, stroke: `M${line}` };
  };
  const live = area((p) => p.liveBytes);
  const leaked = area((p) => p.leakedBytes);
  const hasLeak = series.points.some((p) => p.leakedBytes > 0);

  const parts: string[] = [open(width, height, title)];
  for (const fraction of [0, 0.5, 1]) {
    const yy = y(maxY * fraction);
    parts.push(`<line x1="${String(m.left)}" x2="${String(m.left + plotW)}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" stroke="${GRID}" stroke-width="1"/>`);
    parts.push(text(m.left - 6, yy + 4, formatCount(Math.round(maxY * fraction)), `text-anchor="end" fill="${MUTED}"`));
  }
  for (const step of [...new Set([first, Math.round((first + last) / 2), last])]) {
    parts.push(text(x(step), base + 14, formatCount(step), `text-anchor="middle" fill="${MUTED}"`));
  }
  parts.push(`<path d="${live.fill}" fill="${LIVE_COLOR}" fill-opacity="0.18"/><path d="${live.stroke}" fill="none" stroke="${LIVE_COLOR}" stroke-width="2"/>`);
  if (hasLeak) parts.push(`<path d="${leaked.fill}" fill="${LEAK_COLOR}" fill-opacity="0.28"/><path d="${leaked.stroke}" fill="none" stroke="${LEAK_COLOR}" stroke-width="2"/>`);

  const peakY = y(series.peak.bytes);
  if (series.peak.atStop) {
    const peakX = x(Math.min(last, Math.max(first, series.peak.step)));
    const label = `Peak ${formatBytes(series.peak.bytes)} @ step ${formatCount(series.peak.step)}`;
    parts.push(`<circle cx="${peakX.toFixed(1)}" cy="${peakY.toFixed(1)}" r="4" fill="${LIVE_COLOR}" stroke="#ffffff" stroke-width="2"/>`);
    parts.push(text(Math.min(Math.max(peakX, m.left + 70), m.left + plotW - 70), Math.max(m.top - 6, peakY - 8), label, 'text-anchor="middle" font-weight="600"'));
  } else {
    // No recorded stop held the peak live, so it has no point on the curve: mark its level.
    parts.push(`<line x1="${String(m.left)}" x2="${String(m.left + plotW)}" y1="${peakY.toFixed(1)}" y2="${peakY.toFixed(1)}" stroke="${LIVE_COLOR}" stroke-width="1.5" stroke-dasharray="6 4"/>`);
    parts.push(text(m.left + 6, Math.max(m.top - 6, peakY - 6), `Peak ${formatBytes(series.peak.bytes)}, between recorded stops`, 'font-weight="600"'));
  }

  parts.push(text(m.left + plotW / 2, height - 4, "Step", `text-anchor="middle" fill="${MUTED}"`));
  parts.push(text(12, m.top + plotH / 2, "Heap bytes", `text-anchor="middle" fill="${MUTED}" transform="rotate(-90 12 ${(m.top + plotH / 2).toFixed(1)})"`));
  const legendX = m.left + plotW - 200;
  parts.push(`<rect x="${String(legendX)}" y="6" width="10" height="10" rx="2" fill="${LIVE_COLOR}"/>`, text(legendX + 14, 15, "Live bytes"));
  parts.push(`<rect x="${String(legendX + 92)}" y="6" width="10" height="10" rx="2" fill="${LEAK_COLOR}"/>`, text(legendX + 106, 15, "Leaked bytes"));
  parts.push("</svg>");
  return parts.join("");
}

/** Share of all instructions executed in the user's code versus libraries. */
export function costBarSvg(split: { user: number; library: number }): string {
  const width = 720;
  const barW = width - 2;
  const userW = (Math.max(0, Math.min(100, split.user)) / 100) * barW;
  const gap = userW > 0 && userW < barW ? 2 : 0;
  const parts = [open(width, 52, "Share of executed instructions: your code versus libraries")];
  if (userW > 0) parts.push(`<rect x="1" y="4" width="${Math.max(0, userW - gap / 2).toFixed(1)}" height="20" rx="4" fill="${LIVE_COLOR}"/>`);
  if (userW < barW) parts.push(`<rect x="${(1 + userW + gap / 2).toFixed(1)}" y="4" width="${Math.max(0, barW - userW - gap / 2).toFixed(1)}" height="20" rx="4" fill="${LIBRARY_COLOR}"/>`);
  parts.push(`<rect x="1" y="34" width="10" height="10" rx="2" fill="${LIVE_COLOR}"/>`, text(15, 43, `Your code ${split.user.toFixed(1)}%`));
  parts.push(`<rect x="160" y="34" width="10" height="10" rx="2" fill="${LIBRARY_COLOR}"/>`, text(174, 43, `Library ${split.library.toFixed(1)}%`));
  parts.push("</svg>");
  return parts.join("");
}
