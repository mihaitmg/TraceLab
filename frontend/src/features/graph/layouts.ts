/**
 * Deterministic, pure node placement. Cytoscape only animates to these positions
 * (`preset`), except for the organic mode, which seeds `cose` with `laneLayout` and
 * then runs `separate` as an anti-overlap guard.
 */
import { naturalCompare, round, type LayoutEdge, type LayoutNode, type Positions } from "./layoutGeometry";
import { layeredLayout } from "./layeredLayout";
import { laneLayout, ringLayout } from "./listLayouts";
import type { Topology } from "./topology";
import { treeLayout } from "./treeLayout";

export { gridLayout, placeContainers, type LayoutEdge, type LayoutNode, type Point, type Positions } from "./layoutGeometry";
export { backEdges, layeredLayout, layeredRanks, longestPathRanks } from "./layeredLayout";
export { chainOrder, cycleOrder, laneLayout, ringLayout } from "./listLayouts";
export { treeChildren, treeLayout } from "./treeLayout";

export type ViewKind = "logical" | "physical";
export type LayoutMode = "auto" | "hierarchical" | "organic" | "circular";
export type Strategy = "tree" | "layered" | "lanes" | "ring" | "organic";

export const LAYOUT_MODES: readonly { mode: LayoutMode; label: string; tag: string }[] = [
  { mode: "auto", label: "Auto (Default)", tag: "Auto" },
  { mode: "hierarchical", label: "Hierarchical (Tree)", tag: "Tree" },
  { mode: "organic", label: "Organic (Scattered)", tag: "Organic" },
  { mode: "circular", label: "Circular (Ring)", tag: "Ring" },
];

/** Minimum centre distance the organic anti-overlap guard enforces. */
export const MIN_RADIAL = 155;

export function chooseStrategy(view: ViewKind, topology: Topology, mode: LayoutMode): Strategy {
  const treeLike = topology.kind === "tree" || topology.kind === "forest" || topology.kind === "isolated" || topology.kind === "single";
  if (mode === "organic") return "organic";
  if (mode === "circular") return "ring";
  if (mode === "hierarchical") return treeLike || topology.kind.endsWith("list") ? "tree" : "layered";
  if (view === "logical") return treeLike || topology.kind === "linear-list" ? "tree" : "layered";
  switch (topology.kind) {
    case "linear-list":
    case "doubly-list":
      return "lanes";
    case "circular-list":
      return "ring";
    case "dag":
      // Convergent pointers between binary tree nodes only occur mid-rotation: keep
      // the tree drawing stable instead of switching algorithms for a few steps.
      return topology.binary ? "tree" : "layered";
    case "graph":
      return "organic";
    default:
      return "tree";
  }
}

/**
 * Majority vote between the current stop's value and its recorded neighbours (ties
 * keep the current one). Some shapes are ambiguous for a single stop (a rotating tree
 * briefly looks like a doubly linked list); the recording around the stop settles
 * them, so the drawing and its topology label do not flip for one step.
 */
export function majority<T>(current: T, neighbours: readonly T[]): T {
  const counts = new Map<T, number>([[current, 1]]);
  for (const s of neighbours) counts.set(s, (counts.get(s) ?? 0) + 1);
  let best = current;
  let bestCount = counts.get(current) ?? 1;
  for (const [value, count] of counts) {
    if (count > bestCount) {
      best = value;
      bestCount = count;
    }
  }
  return best;
}

export function smoothStrategy(current: Strategy, neighbours: readonly Strategy[]): Strategy {
  return majority(current, neighbours);
}

// ------------------------------------------------------------------ anti-overlap guard
/**
 * Push overlapping nodes apart: boxes must clear each other by `gap`, and centres must
 * be at least `minRadial` apart. Each pair moves symmetrically along the line between
 * centres (or a deterministic angle when they coincide). Returns a new map.
 */
export function separate(positions: Positions, sizes: ReadonlyMap<string, { width: number; height: number }>, options: { minRadial?: number; gap?: number; iterations?: number } = {}): Positions {
  const minRadial = options.minRadial ?? MIN_RADIAL;
  const gap = options.gap ?? 24;
  const result: Positions = new Map([...positions].map(([id, p]) => [id, { ...p }]));
  const ids = [...result.keys()].sort(naturalCompare);
  for (let pass = 0; pass < (options.iterations ?? 24); pass++) {
    let moved = false;
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        const a = result.get(ids[i] ?? "");
        const b = result.get(ids[j] ?? "");
        const sa = sizes.get(ids[i] ?? "") ?? { width: 0, height: 0 };
        const sb = sizes.get(ids[j] ?? "") ?? { width: 0, height: 0 };
        if (!a || !b) continue;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const distance = Math.hypot(dx, dy);
        const overlapX = (sa.width + sb.width) / 2 + gap - Math.abs(dx);
        const overlapY = (sa.height + sb.height) / 2 + gap - Math.abs(dy);
        const boxesOverlap = overlapX > 0 && overlapY > 0;
        if (!boxesOverlap && distance >= minRadial) continue;
        const angle = distance < 1 ? (2 * Math.PI * j) / ids.length : Math.atan2(dy, dx);
        // Smallest push that clears the boxes along this direction, and the radial floor.
        const cos = Math.abs(Math.cos(angle));
        const sin = Math.abs(Math.sin(angle));
        const clearBox = Math.min(cos > 1e-6 ? ((sa.width + sb.width) / 2 + gap) / cos : Infinity, sin > 1e-6 ? ((sa.height + sb.height) / 2 + gap) / sin : Infinity);
        const target = Math.max(minRadial, boxesOverlap ? clearBox : 0);
        const push = (target - distance) / 2 + 0.5;
        if (push <= 0) continue;
        a.x -= push * Math.cos(angle);
        a.y -= push * Math.sin(angle);
        b.x += push * Math.cos(angle);
        b.y += push * Math.sin(angle);
        moved = true;
      }
    }
    if (!moved) break;
  }
  for (const [id, p] of result) result.set(id, round(p));
  return result;
}

// ------------------------------------------------------------------ dispatch
/** Positions for the deterministic strategies; the organic seed for `cose`. */
export function computePositions(strategy: Strategy, nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], topology: Topology): Positions {
  switch (strategy) {
    case "tree":
      return treeLayout(nodes, edges, topology);
    case "layered":
      return layeredLayout(nodes, edges, topology);
    case "ring":
      return ringLayout(nodes, edges, topology);
    case "lanes":
    case "organic":
      return laneLayout(nodes, edges, topology);
  }
}
