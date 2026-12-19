/**
 * Shared vocabulary of the deterministic layouts: node and edge inputs, spacing
 * constants, and the placement helpers every strategy finishes with (the isolated-node
 * grid and header containers to the left of what they point at).
 */
import type { Topology } from "./topology";

export interface Point {
  x: number;
  y: number;
}

export type Positions = Map<string, Point>;

export interface LayoutNode {
  id: string;
  width: number;
  height: number;
  pointers: readonly string[];
  /** Width of the floating badge rows above the card, when wider than the card. */
  badgeWidth?: number;
}

export interface LayoutEdge {
  source: string;
  target: string;
  label: string;
  slot: number;
}

export const NODE_SEP = 48;
export const RANK_SEP = 90;
export const ORIGIN: Point = { x: 160, y: 120 };

export function naturalCompare(a: string, b: string): number {
  return a.localeCompare(b, undefined, { numeric: true });
}

/** Compare score tuples element by element (`Infinity` sorts last, equal to itself). */
export function lexicographic(a: readonly number[], b: readonly number[]): number {
  for (let k = 0; k < Math.min(a.length, b.length); k++) {
    const x = a[k] ?? 0;
    const y = b[k] ?? 0;
    if (x !== y) return x < y ? -1 : 1;
  }
  return 0;
}

export function round(p: Point): Point {
  return { x: Math.round(p.x), y: Math.round(p.y) };
}

/** Isolated nodes in a grid to the right of `rightEdge` (or at the origin when alone). */
export function gridLayout(nodes: readonly LayoutNode[], positions: Positions, rightEdge: number | null): void {
  if (nodes.length === 0) return;
  const columns = rightEdge === null ? Math.min(4, Math.ceil(Math.sqrt(nodes.length))) : 2;
  const cellW = Math.max(...nodes.map((n) => n.width)) + NODE_SEP;
  const cellH = Math.max(...nodes.map((n) => n.height)) + NODE_SEP;
  const left = rightEdge === null ? ORIGIN.x : rightEdge + NODE_SEP * 2 + cellW / 2;
  nodes.forEach((n, i) => positions.set(n.id, round({ x: left + (i % columns) * cellW, y: ORIGIN.y + Math.floor(i / columns) * cellH })));
}

export function rightEdgeOf(positions: Positions, nodes: ReadonlyMap<string, LayoutNode>): number | null {
  let edge: number | null = null;
  for (const [id, p] of positions) edge = Math.max(edge ?? -Infinity, p.x + (nodes.get(id)?.width ?? 0) / 2);
  return edge;
}

/**
 * Header structs to the left of what they point at, centred on their targets' span.
 * Several containers stack downwards.
 */
export function placeContainers(containers: readonly LayoutNode[], edges: readonly LayoutEdge[], positions: Positions): void {
  let nextTop: number | null = null;
  for (const container of containers) {
    const targets = edges.filter((e) => e.source === container.id).map((e) => positions.get(e.target)).filter((p): p is Point => p !== undefined);
    const placedXs = [...positions.values()].map((p) => p.x);
    const minX = targets.length > 0 ? Math.min(...targets.map((p) => p.x)) : placedXs.length > 0 ? Math.min(...placedXs) : ORIGIN.x;
    const x = minX - (container.width + RANK_SEP * 2);
    let y = targets.length > 0 ? (Math.min(...targets.map((p) => p.y)) + Math.max(...targets.map((p) => p.y))) / 2 : ORIGIN.y;
    if (nextTop !== null) y = Math.max(y, nextTop + container.height / 2);
    positions.set(container.id, round({ x, y }));
    nextTop = y + container.height / 2 + NODE_SEP;
  }
}

export function split(nodes: readonly LayoutNode[], topology: Pick<Topology, "containers">) {
  const containerIds = new Set(topology.containers);
  return { containers: nodes.filter((n) => containerIds.has(n.id)), backbone: nodes.filter((n) => !containerIds.has(n.id)) };
}
