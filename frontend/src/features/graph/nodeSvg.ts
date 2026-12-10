/**
 * SVG images for Cytoscape nodes: struct memory cards (physical view) and circular
 * vertices (logical view). Pure string builders, so every visual state is unit-testable.
 */
import { shortAddress, truncate } from "../../lib/format";
import type { FieldRow } from "./fieldRows";

export const CARD_WIDTH = 220;
export const CARD_HEADER = 28;
export const CARD_ROW = 20;
export const CARD_MIN_HEIGHT = 72;
export const TCACHE_FOOTER = 18;
export const VERTEX_SIZE = 70;

const FONT = "JetBrains Mono, ui-monospace, monospace";
const KEY_CHARS = 12;
const VALUE_CHARS = 17;

/**
 * - `live`: reachable block no stack variable points at;
 * - `pointed`: a stack variable (or table slot) points at it;
 * - `freed`: released by an observed `free()` call;
 * - `tcache`: glibc tcache metadata found in its bytes (released by a path the
 *   source-level tracking missed);
 * - `retained`: missing from this stop but kept for the grace window (epilogue `}`);
 * - `leaked`: proven unreachable while still allocated (a live leak), replayed to the end.
 */
export type CardTone = "live" | "pointed" | "freed" | "tcache" | "retained" | "leaked";

export interface MemoryCard {
  /** Header title: the block address, or the backend label for non-address nodes. */
  title: string;
  typeName: string;
  rows: readonly FieldRow[];
  tone: CardTone;
  /** Freed but still referenced by a stack variable or a live block. */
  dangling: boolean;
  /** A leaked block reachable only from another lost block. */
  indirect?: boolean;
}

export type VertexTone = "idle" | "pointed" | "finite";

export interface VertexCard {
  index: string;
  metric: string | null;
  tone: VertexTone;
}

export interface NodeImage {
  uri: string;
  width: number;
  height: number;
}

interface Palette {
  border: string;
  header: string;
  body: string;
  dot: string;
  key: string;
  tag: string;
  dash: string | null;
}

export const CARD_PALETTES: Readonly<Record<CardTone, Palette>> = {
  live: { border: "#475569", header: "#1e293b", body: "#0f172a", dot: "#94a3b8", key: "#7dd3fc", tag: "#cbd5e1", dash: null },
  pointed: { border: "#38bdf8", header: "#0c4a6e", body: "#0f172a", dot: "#38bdf8", key: "#38bdf8", tag: "#bae6fd", dash: null },
  freed: { border: "#ef4444", header: "#450a0a", body: "#18181b", dot: "#f87171", key: "#f87171", tag: "#fecaca", dash: "6,4" },
  tcache: { border: "#d946ef", header: "#4a044e", body: "#18181b", dot: "#e879f9", key: "#f0abfc", tag: "#f5d0fe", dash: "2,3" },
  retained: { border: "#334155", header: "#111827", body: "#0b1120", dot: "#475569", key: "#64748b", tag: "#94a3b8", dash: "4,4" },
  leaked: { border: "#f97316", header: "#431407", body: "#18181b", dot: "#fb923c", key: "#fdba74", tag: "#fed7aa", dash: "1,3" },
};

const VALUE_COLORS: Readonly<Record<FieldRow["kind"], string>> = {
  null: "#64748b",
  pointer: "#fbbf24",
  infinity: "#a5b4fc",
  number: "#34d399",
  char: "#f9a8d4",
  string: "#f9a8d4",
  summary: "#38bdf8",
  text: "#cbd5e1",
};

export function escapeXml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function toDataUri(svg: string): string {
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

export function cardHeight(rowCount: number, tone: CardTone): number {
  const body = CARD_HEADER + 10 + Math.max(1, rowCount) * CARD_ROW;
  return Math.max(CARD_MIN_HEIGHT, body + (tone === "tcache" ? TCACHE_FOOTER : 0));
}

/** The text shown for one field value: `⏚ NULL`, `→ 0x…4050a0`, or the value itself. */
export function displayValue(row: FieldRow): string {
  if (row.kind === "null") return "⏚ NULL";
  if (row.kind === "pointer") return `→ ${shortAddress(row.value)}`;
  return truncate(row.value, VALUE_CHARS);
}

export function cardTag(card: Pick<MemoryCard, "tone" | "typeName" | "indirect">): string {
  if (card.tone === "leaked") return card.indirect ? "LEAKED · INDIRECT" : "LEAKED";
  if (card.tone === "freed") return "FREED";
  if (card.tone === "tcache") return "TCACHE";
  return truncate(card.typeName.replace(/^(const\s+)?struct\s+/, "").trim() || "struct", 14);
}

function rowSvg(row: FieldRow, index: number, card: MemoryCard, palette: Palette): string {
  const top = CARD_HEADER + 5 + index * CARD_ROW;
  const baseline = top + 14;
  const released = card.tone === "freed" || card.tone === "tcache";
  const divider = index > 0 ? `<line x1="8" y1="${top}" x2="${CARD_WIDTH - 8}" y2="${top}" stroke="#1e293b" stroke-width="1"/>` : "";
  const valueColor = released ? "#fca5a5" : card.tone === "retained" ? "#64748b" : VALUE_COLORS[row.kind];
  const strike = released && row.kind !== "null" ? ' text-decoration="line-through"' : "";
  return (
    `<g>${divider}` +
    `<text x="12" y="${baseline}" font-family="${FONT}" font-size="10.5" font-weight="600" fill="${palette.key}">${escapeXml(truncate(row.key, KEY_CHARS))}:</text>` +
    `<text x="${CARD_WIDTH - 12}" y="${baseline}" text-anchor="end" font-family="${FONT}" font-size="10.5" font-weight="700" fill="${valueColor}"${strike}>${escapeXml(displayValue(row))}</text>` +
    `</g>`
  );
}

export function memoryCardSvg(card: MemoryCard): NodeImage {
  const palette = CARD_PALETTES[card.tone];
  const width = CARD_WIDTH;
  const height = cardHeight(card.rows.length, card.tone);
  const dash = palette.dash ? ` stroke-dasharray="${palette.dash}"` : "";
  const rows =
    card.rows.length === 0
      ? `<text x="12" y="${CARD_HEADER + 20}" font-family="${FONT}" font-size="10.5" fill="#64748b">(no readable fields)</text>`
      : card.rows.map((row, i) => rowSvg(row, i, card, palette)).join("");
  const warning = card.dangling
    ? `<path d="M ${width - 18} ${height - 8} l 6 -11 l 6 11 z" fill="#f59e0b"/><text x="${width - 12}" y="${height - 9.5}" text-anchor="middle" font-family="${FONT}" font-size="8" font-weight="800" fill="#1c1917">!</text>`
    : "";
  const footer =
    card.tone === "tcache"
      ? `<text x="12" y="${height - 8}" font-family="${FONT}" font-size="9" font-style="italic" fill="#e879f9">allocator metadata in bytes</text>`
      : "";
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">` +
    `<rect x="1.5" y="1.5" width="${width - 3}" height="${height - 3}" rx="7" fill="${palette.body}" stroke="${palette.border}" stroke-width="2"${dash}/>` +
    `<path d="M 3 8.5 Q 3 3 8.5 3 L ${width - 8.5} 3 Q ${width - 3} 3 ${width - 3} 8.5 L ${width - 3} ${CARD_HEADER} L 3 ${CARD_HEADER} Z" fill="${palette.header}"/>` +
    `<line x1="2" y1="${CARD_HEADER}" x2="${width - 2}" y2="${CARD_HEADER}" stroke="${palette.border}" stroke-width="1.2"/>` +
    `<circle cx="12" cy="${CARD_HEADER / 2 + 0.5}" r="3.2" fill="${palette.dot}"/>` +
    `<text x="20" y="${CARD_HEADER / 2 + 4}" font-family="${FONT}" font-size="11" font-weight="700" fill="#f8fafc">${escapeXml(truncate(card.title, 16))}</text>` +
    `<text x="${width - 10}" y="${CARD_HEADER / 2 + 3.5}" text-anchor="end" font-family="${FONT}" font-size="9.5" font-weight="700" fill="${palette.tag}">[${escapeXml(cardTag(card))}]</text>` +
    rows +
    footer +
    warning +
    `</svg>`;
  return { uri: toDataUri(svg), width, height };
}

const VERTEX_COLORS: Readonly<Record<VertexTone, { border: string; fill: string }>> = {
  idle: { border: "#38bdf8", fill: "#0f172a" },
  pointed: { border: "#f59e0b", fill: "#082f49" },
  finite: { border: "#10b981", fill: "#022c22" },
};

/** A 70×70 vertex matching the `ellipse` node footprint, so arrowheads stop at its ring. */
export function vertexSvg(vertex: VertexCard): NodeImage {
  const size = VERTEX_SIZE;
  const { border, fill } = VERTEX_COLORS[vertex.tone];
  const metric = vertex.metric
    ? `<text x="${size / 2}" y="48" text-anchor="middle" font-family="${FONT}" font-size="9.5" font-weight="700" fill="#34d399">${escapeXml(truncate(vertex.metric, 11))}</text>`
    : "";
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">` +
    `<circle cx="${size / 2}" cy="${size / 2}" r="${size / 2 - 2.5}" fill="${fill}" stroke="${border}" stroke-width="3"/>` +
    `<text x="${size / 2}" y="${vertex.metric ? 31 : 39}" text-anchor="middle" font-family="${FONT}" font-size="12" font-weight="800" fill="#f8fafc">Node ${escapeXml(truncate(vertex.index, 4))}</text>` +
    metric +
    `</svg>`;
  return { uri: toDataUri(svg), width: size, height: size };
}
