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

/*
 * The heap chart's header, top down: the legend band, then the Peak label's band, then
 * the plot. The scale's top is the peak, so the peak dot (or its dashed level) always
 * lies on the plot's top edge; giving the label its own band above that edge keeps it
 * off the legend and the curve whatever the curve's shape.
 */
const LEGEND_Y = 4;
const LEGEND_SWATCH = 10;
const PLOT_TOP = 46;
const PEAK_BASELINE = PLOT_TOP - 12;
/** How far the Peak label's anchor sits outside the peak dot, toward the plot's inside. */
const PEAK_NUDGE = 4;
/** Room the rotated "Heap bytes" title takes at the left edge, and the tick labels' gap to the plot. */
const AXIS_TITLE_ROOM = 22;
const TICK_GAP = 6;
/** A generous width of an 11px label character, to size the margin the tick labels need. */
const CHAR_WIDTH = 11 * 0.62;

/** Live and leaked heap bytes over the recorded steps, with the peak marked. */
export function heapChartSvg(series: HeapSeries, opts: { width?: number; height?: number } = {}): string {
  const width = opts.width ?? 720;
  const height = opts.height ?? 256;
  const title = "Tracked heap bytes over the recorded steps";
  if (series.points.length === 0 || series.peak === null) {
    return `${open(width, 60, title)}${text(width / 2, 34, "No heap activity recorded", `text-anchor="middle" fill="${MUTED}"`)}</svg>`;
  }
  const maxY = Math.max(1, series.peak.bytes, ...series.points.map((p) => Math.max(p.liveBytes, p.leakedBytes)));
  const yTicks = [0, 0.5, 1].map((fraction) => ({ fraction, label: formatCount(Math.round(maxY * fraction)) }));
  // The left margin grows with the widest tick label, so a large byte count never runs off the figure.
  const tickWidth = Math.max(...yTicks.map((t) => t.label.length)) * CHAR_WIDTH;
  const m = { left: Math.max(64, Math.ceil(AXIS_TITLE_ROOM + tickWidth + TICK_GAP)), right: 16, top: PLOT_TOP, bottom: 36 };
  const plotW = width - m.left - m.right;
  const plotH = height - m.top - m.bottom;
  const first = series.points[0]?.step ?? 0;
  const last = series.points.at(-1)?.step ?? first;
  const span = Math.max(1, last - first);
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
  for (const { fraction, label } of yTicks) {
    const yy = y(maxY * fraction);
    parts.push(`<line x1="${String(m.left)}" x2="${String(m.left + plotW)}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" stroke="${GRID}" stroke-width="1"/>`);
    parts.push(text(m.left - TICK_GAP, yy + 4, label, `text-anchor="end" fill="${MUTED}"`));
  }
  // The end ticks align to the plot's edges rather than centre on them, so they stay on the figure.
  for (const step of [...new Set([first, Math.round((first + last) / 2), last])]) {
    const anchor = step === first ? "start" : step === last ? "end" : "middle";
    parts.push(text(x(step), base + 14, formatCount(step), `text-anchor="${anchor}" fill="${MUTED}"`));
  }
  parts.push(`<path d="${live.fill}" fill="${LIVE_COLOR}" fill-opacity="0.18"/><path d="${live.stroke}" fill="none" stroke="${LIVE_COLOR}" stroke-width="2"/>`);
  if (hasLeak) parts.push(`<path d="${leaked.fill}" fill="${LEAK_COLOR}" fill-opacity="0.28"/><path d="${leaked.stroke}" fill="none" stroke="${LEAK_COLOR}" stroke-width="2"/>`);

  // The label sits in its band above the plot, over the peak: it grows rightwards from a
  // peak in the left half and leftwards from one in the right half, so it stays inside
  // the plot's width.
  const peakY = y(series.peak.bytes);
  if (series.peak.atStop) {
    const peakX = x(Math.min(last, Math.max(first, series.peak.step)));
    const label = `Peak ${formatBytes(series.peak.bytes)} @ step ${formatCount(series.peak.step)}`;
    const rightHalf = peakX > m.left + plotW / 2;
    const anchorX = rightHalf ? Math.min(m.left + plotW, peakX + PEAK_NUDGE) : Math.max(m.left, peakX - PEAK_NUDGE);
    parts.push(`<circle cx="${peakX.toFixed(1)}" cy="${peakY.toFixed(1)}" r="4" fill="${LIVE_COLOR}" stroke="#ffffff" stroke-width="2"/>`);
    parts.push(text(anchorX, PEAK_BASELINE, label, `text-anchor="${rightHalf ? "end" : "start"}" font-weight="600"`));
  } else {
    // No recorded stop held the peak live, so it has no point on the curve: mark its level.
    parts.push(`<line x1="${String(m.left)}" x2="${String(m.left + plotW)}" y1="${peakY.toFixed(1)}" y2="${peakY.toFixed(1)}" stroke="${LIVE_COLOR}" stroke-width="1.5" stroke-dasharray="6 4"/>`);
    parts.push(text(m.left, PEAK_BASELINE, `Peak ${formatBytes(series.peak.bytes)}, between recorded stops`, 'text-anchor="start" font-weight="600"'));
  }

  parts.push(text(m.left + plotW / 2, height - 4, "Step", `text-anchor="middle" fill="${MUTED}"`));
  parts.push(text(12, m.top + plotH / 2, "Heap bytes", `text-anchor="middle" fill="${MUTED}" transform="rotate(-90 12 ${(m.top + plotH / 2).toFixed(1)})"`));
  const legendX = m.left + plotW - 200;
  const swatch = (sx: number, color: string) => `<rect x="${String(sx)}" y="${String(LEGEND_Y)}" width="${String(LEGEND_SWATCH)}" height="${String(LEGEND_SWATCH)}" rx="2" fill="${color}"/>`;
  const legendBaseline = LEGEND_Y + LEGEND_SWATCH - 1;
  parts.push(swatch(legendX, LIVE_COLOR), text(legendX + 14, legendBaseline, "Live bytes"));
  parts.push(swatch(legendX + 92, LEAK_COLOR), text(legendX + 106, legendBaseline, "Leaked bytes"));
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
