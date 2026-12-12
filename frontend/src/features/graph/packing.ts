/**
 * Weakly connected components of the drawn graph, and their packing once each one has
 * been laid out on its own. Independent structures (a graph and a BFS queue, two lists,
 * a tree and a detached freed card) get disjoint boxes, so no edge of one ever crosses
 * another. Components are ordered by a stable anchor (the lowest address among their
 * roots), so stepping through enqueues, dequeues and frees never reshuffles them.
 */
import type { Bends } from "./edgeBends";
import { bendKeys } from "./edgeBends";
import type { LayoutEdge, LayoutNode, Point, Positions } from "./layouts";

/** Gap between the boxes of two components. */
export const COMPONENT_GAP = 72;
/** Gap between two singleton cards in the same row. */
export const SINGLETON_GAP = 48;
/**
 * Room kept above every component for two rows of floating badges (`[FREED]`,
 * `head ↓`). Constant, so a badge appearing on a step never moves the components below.
 */
export const BADGE_RESERVE = 56;
/** Height of a root's self-loop (`n->parent = n`) drawn above its card. */
export const LOOP_RESERVE = 56;
/** Room around the apex of a bent skip edge for its label. */
const BEND_MARGIN = 20;
/** Singletons wrap at the widest structure, or at least this many cards per row. */
const SINGLETON_ROW_MIN = 4;
/** Columns of the singleton grid beside a row of trees. */
const SINGLETON_ROW_COLUMNS = 2;

export interface Extent {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** Side by side (a forest: roots aligned on one row) or stacked (anything else). */
export type Arrangement = "row" | "column";

export interface PackItem {
  extent: Extent;
  singleton: boolean;
}

/**
 * Weakly connected components (edges taken undirected, self-loops ignored). Members
 * keep the input order, and components are listed by their first member.
 */
export function weakComponents(nodes: readonly Pick<LayoutNode, "id">[], edges: readonly Pick<LayoutEdge, "source" | "target">[]): string[][] {
  const ids = new Set(nodes.map((n) => n.id));
  const neighbours = new Map<string, string[]>(nodes.map((n) => [n.id, []]));
  for (const e of edges) {
    if (e.source === e.target || !ids.has(e.source) || !ids.has(e.target)) continue;
    neighbours.get(e.source)?.push(e.target);
    neighbours.get(e.target)?.push(e.source);
  }
  const owner = new Map<string, number>();
  let count = 0;
  for (const n of nodes) {
    if (owner.has(n.id)) continue;
    const queue = [n.id];
    owner.set(n.id, count);
    while (queue.length > 0) {
      const id = queue.shift() ?? "";
      for (const next of neighbours.get(id) ?? []) {
        if (owner.has(next)) continue;
        owner.set(next, count);
        queue.push(next);
      }
    }
    count++;
  }
  const components: string[][] = Array.from({ length: count }, () => []);
  for (const n of nodes) components[owner.get(n.id) ?? 0]?.push(n.id);
  return components;
}

function address(id: string): bigint | null {
  return /^0x[0-9a-f]+$/i.test(id) ? BigInt(id) : null;
}

/** Addresses numerically (lowest first), then any other id in natural order. */
export function compareIds(a: string, b: string): number {
  const x = address(a);
  const y = address(b);
  if (x !== null && y !== null) return x < y ? -1 : x > y ? 1 : 0;
  if (x !== null) return -1;
  if (y !== null) return 1;
  return a.localeCompare(b, undefined, { numeric: true });
}

function lowest(ids: readonly string[]): string {
  return [...ids].sort(compareIds)[0] ?? "";
}

/**
 * Stable identity of a component: its lowest-addressed root (a node nothing else in the
 * component points at), or its lowest address when every node is pointed at (a ring).
 * A header struct or a list head stays put while nodes are linked in and out behind it.
 */
export function componentAnchor(ids: readonly string[], edges: readonly Pick<LayoutEdge, "source" | "target">[]): string {
  const members = new Set(ids);
  const pointedAt = new Set(edges.filter((e) => e.source !== e.target && members.has(e.source) && members.has(e.target)).map((e) => e.target));
  const roots = ids.filter((id) => !pointedAt.has(id));
  return lowest(roots.length > 0 ? roots : ids);
}

/** Multi-node structures first, then singletons, each group by anchor. */
export function orderComponents(components: readonly string[][], edges: readonly Pick<LayoutEdge, "source" | "target">[]): string[][] {
  return components
    .map((ids) => ({ ids, anchor: componentAnchor(ids, edges) }))
    .sort((a, b) => Number(a.ids.length === 1) - Number(b.ids.length === 1) || compareIds(a.anchor, b.anchor))
    .map(({ ids }) => ids);
}

/**
 * Box a laid-out component occupies on the canvas: its cards, the widest badge row
 * over each card, a root's self-loop, the apex of every bent edge, and the badge
 * reserve above it all.
 */
export function componentExtent(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], positions: Positions, bends: Bends): Extent {
  const extent: Extent = { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity };
  const grow = (left: number, top: number, right: number, bottom: number) => {
    extent.left = Math.min(extent.left, left);
    extent.top = Math.min(extent.top, top);
    extent.right = Math.max(extent.right, right);
    extent.bottom = Math.max(extent.bottom, bottom);
  };
  const looped = new Set(edges.filter((e) => e.source === e.target).map((e) => e.source));
  for (const n of nodes) {
    const p = positions.get(n.id);
    if (!p) continue;
    const half = Math.max(n.width, n.badgeWidth ?? 0) / 2;
    grow(p.x - half, p.y - n.height / 2 - (looped.has(n.id) ? LOOP_RESERVE : 0), p.x + half, p.y + n.height / 2);
  }
  const keys = bendKeys(edges);
  edges.forEach((e, i) => {
    const bend = bends.get(keys[i] ?? "") ?? 0;
    const from = positions.get(e.source);
    const to = positions.get(e.target);
    if (bend === 0 || !from || !to) return;
    const length = Math.hypot(to.x - from.x, to.y - from.y);
    if (length < 1) return;
    // A one-control-point bezier peaks halfway to its control point, on the normal (-uy, ux).
    const apex = { x: (from.x + to.x) / 2 - ((to.y - from.y) / length) * (bend / 2), y: (from.y + to.y) / 2 + ((to.x - from.x) / length) * (bend / 2) };
    grow(apex.x - BEND_MARGIN, apex.y - BEND_MARGIN, apex.x + BEND_MARGIN, apex.y + BEND_MARGIN);
  });
  if (!Number.isFinite(extent.left)) return { left: 0, top: 0, right: 0, bottom: 0 };
  extent.top -= BADGE_RESERVE;
  return extent;
}

const widthOf = (e: Extent) => e.right - e.left;
const heightOf = (e: Extent) => e.bottom - e.top;

/** Left-to-right rows from (`left`, `top`), wrapping before `wrap` is exceeded. */
function flow(items: readonly PackItem[], left: number, top: number, wrap: number, offsets: Map<PackItem, Point>): void {
  let x = left;
  let rowTop = top;
  let rowHeight = 0;
  for (const item of items) {
    const w = widthOf(item.extent);
    if (x > left && x + w > left + wrap) {
      x = left;
      rowTop += rowHeight + COMPONENT_GAP;
      rowHeight = 0;
    }
    offsets.set(item, { x: x - item.extent.left, y: rowTop - item.extent.top });
    x += w + SINGLETON_GAP;
    rowHeight = Math.max(rowHeight, heightOf(item.extent));
  }
}

/**
 * Translation of every item so no two boxes intersect. In a column, structures stack
 * downwards left-aligned at x = 0 and singletons wrap in rows below them; in a row,
 * structures sit side by side top-aligned at y = 0 and singletons form a small grid to
 * their right (where a tree layout puts lonely roots).
 */
export function packOffsets(items: readonly PackItem[], arrangement: Arrangement): Point[] {
  const offsets = new Map<PackItem, Point>();
  const structures = items.filter((i) => !i.singleton);
  const singletons = items.filter((i) => i.singleton);
  const cell = Math.max(0, ...singletons.map((i) => widthOf(i.extent))) + SINGLETON_GAP;
  let cursor = 0;
  for (const item of structures) {
    offsets.set(item, arrangement === "column" ? { x: -item.extent.left, y: cursor - item.extent.top } : { x: cursor - item.extent.left, y: -item.extent.top });
    cursor += (arrangement === "column" ? heightOf(item.extent) : widthOf(item.extent)) + COMPONENT_GAP;
  }
  if (arrangement === "column") {
    const widest = Math.max(0, ...structures.map((i) => widthOf(i.extent)));
    flow(singletons, 0, cursor, Math.max(widest, cell * SINGLETON_ROW_MIN - SINGLETON_GAP), offsets);
  } else {
    flow(singletons, cursor, 0, cell * SINGLETON_ROW_COLUMNS - SINGLETON_GAP, offsets);
  }
  return items.map((i) => offsets.get(i) ?? { x: 0, y: 0 });
}

export function translate(extent: Extent, by: Point): Extent {
  return { left: extent.left + by.x, top: extent.top + by.y, right: extent.right + by.x, bottom: extent.bottom + by.y };
}

export function intersects(a: Extent, b: Extent): boolean {
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}
