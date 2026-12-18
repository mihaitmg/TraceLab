/**
 * Deterministic, pure node placement. Cytoscape only animates to these positions
 * (`preset`), except for the organic mode, which seeds `cose` with `laneLayout` and
 * then runs `separate` as an anti-overlap guard.
 */
import type { Topology } from "./topology";
import { mutualPairs, simpleEdges } from "./topology";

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
const NODE_SEP = 48;
const RANK_SEP = 90;
/**
 * Extra gap between layered ranks when edges carry labels: a label drawn along an edge
 * between two ranks must clear both nodes and the pointer badges above the lower one.
 */
const LABEL_RANK_PAD = 40;
const ORIGIN: Point = { x: 160, y: 120 };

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

// ------------------------------------------------------------------ helpers
function naturalCompare(a: string, b: string): number {
  return a.localeCompare(b, undefined, { numeric: true });
}

/** Stack-pointed nodes first, then input order: where walks and trees start. */
function byPointers(nodes: readonly LayoutNode[]): LayoutNode[] {
  return nodes.map((n, i) => ({ n, i })).sort((a, b) => Math.sign(b.n.pointers.length) - Math.sign(a.n.pointers.length) || a.i - b.i).map(({ n }) => n);
}

/** Compare score tuples element by element (`Infinity` sorts last, equal to itself). */
function lexicographic(a: readonly number[], b: readonly number[]): number {
  for (let k = 0; k < Math.min(a.length, b.length); k++) {
    const x = a[k] ?? 0;
    const y = b[k] ?? 0;
    if (x !== y) return x < y ? -1 : 1;
  }
  return 0;
}

function round(p: Point): Point {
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

function rightEdgeOf(positions: Positions, nodes: ReadonlyMap<string, LayoutNode>): number | null {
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

function split(nodes: readonly LayoutNode[], topology: Pick<Topology, "containers">) {
  const containerIds = new Set(topology.containers);
  return { containers: nodes.filter((n) => containerIds.has(n.id)), backbone: nodes.filter((n) => !containerIds.has(n.id)) };
}

// ------------------------------------------------------------------ tidy tree
interface Child {
  id: string;
  slot: number;
}

/** Horizontal reach of a laid-out subtree on each side of its root's centre. */
interface Reach {
  left: number;
  right: number;
}

/**
 * Children of every node, oriented from the roots. For parent-pointer forests the
 * edges are reversed (a node's children are the nodes pointing at it). Edges back to
 * an already placed node (mutual parent links, cross pointers) are ignored.
 */
export function treeChildren(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], reversed: boolean): { roots: string[]; children: Map<string, Child[]> } {
  const ids = new Set(nodes.map((n) => n.id));
  const oriented = simpleEdges(ids, edges).map((e, i) => (reversed ? { source: e.target, target: e.source, slot: i } : { source: e.source, target: e.target, slot: e.slot }));
  const mutual = mutualPairs(oriented);
  const hasParent = new Set(oriented.filter((e) => !mutual.has(e.source < e.target ? `${e.source}|${e.target}` : `${e.target}|${e.source}`)).map((e) => e.target));
  const outgoing = new Map<string, Child[]>();
  for (const e of oriented) outgoing.set(e.source, [...(outgoing.get(e.source) ?? []), { id: e.target, slot: e.slot }]);

  const children = new Map<string, Child[]>(nodes.map((n) => [n.id, []]));
  const visited = new Set<string>();
  const roots: string[] = [];
  const grow = (root: string) => {
    roots.push(root);
    visited.add(root);
    const queue = [root];
    while (queue.length > 0) {
      const id = queue.shift() ?? "";
      for (const child of outgoing.get(id) ?? []) {
        if (visited.has(child.id)) continue;
        visited.add(child.id);
        children.get(id)?.push(child);
        queue.push(child.id);
      }
    }
  };
  const ordered = byPointers(nodes);
  for (const n of ordered) if (!hasParent.has(n.id) && !visited.has(n.id)) grow(n.id);
  for (const n of ordered) if (!visited.has(n.id)) grow(n.id);
  for (const list of children.values()) list.sort((a, b) => a.slot - b.slot || naturalCompare(a.id, b.id));
  return { roots, children };
}

/**
 * Tidy top-down tree: subtree extents, aligned depth rows, and (for binary nodes) a
 * lone child offset to its own side, so a right child never sits under the left slot.
 * Each subtree reserves its left and right reach from its root separately, because a
 * lone child's offset makes it lopsided. Roots without children go into a grid on the right.
 */
export function treeLayout(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], topology: Pick<Topology, "containers" | "reversed" | "binary">): Positions {
  const positions: Positions = new Map();
  const { containers, backbone } = split(nodes, topology);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const { roots, children } = treeChildren(backbone, edges, topology.reversed);
  const unit = Math.max(0, ...backbone.map((n) => n.width)) + NODE_SEP;

  const depthOf = new Map<string, number>();
  const rowHeight: number[] = [];
  /** How far a subtree reaches left and right of its root's centre. */
  const reach = new Map<string, Reach>();
  const reachOf = (id: string): Reach => reach.get(id) ?? { left: unit / 2, right: unit / 2 };
  const span = (r: Reach) => r.left + r.right;
  /**
   * Only a binary tree's child slots name a side; a reversed forest's slot is an edge
   * index, so its lone children stay centred under their parent.
   */
  const leans = topology.binary && !topology.reversed;
  const childTotal = (kids: readonly Child[]) => kids.reduce((sum, c) => sum + span(reachOf(c.id)), 0);
  /**
   * Offset from the children's left edge to the midpoint of the first and last child
   * centres. A parent sits over that midpoint rather than over the middle of the row,
   * so a lopsided subtree never pushes its root past the parent's centre.
   */
  const childMid = (kids: readonly Child[]) => {
    const first = kids[0];
    const last = kids[kids.length - 1];
    if (!first || !last) return 0;
    return (reachOf(first.id).left + childTotal(kids) - reachOf(last.id).right) / 2;
  };
  /** Signed centre offset of a binary node's lone child: toward its own side. */
  const loneShift = (only: Child) => {
    const shift = Math.max(unit * 0.65, span(reachOf(only.id)) * 0.35);
    return only.slot === 0 ? -shift : shift;
  };
  const measure = (id: string, depth: number): Reach => {
    depthOf.set(id, depth);
    rowHeight[depth] = Math.max(rowHeight[depth] ?? 0, byId.get(id)?.height ?? 0);
    const kids = children.get(id) ?? [];
    for (const c of kids) measure(c.id, depth + 1);
    const only = kids[0];
    let r: Reach;
    if (leans && kids.length === 1 && only) {
      const shift = loneShift(only);
      const child = reachOf(only.id);
      r = { left: Math.max(unit / 2, child.left - shift), right: Math.max(unit / 2, child.right + shift) };
    } else {
      const mid = childMid(kids);
      r = { left: Math.max(unit / 2, mid), right: Math.max(unit / 2, childTotal(kids) - mid) };
    }
    reach.set(id, r);
    return r;
  };
  const connected = roots.filter((r) => (children.get(r) ?? []).length > 0);
  const lonely = roots.filter((r) => (children.get(r) ?? []).length === 0);
  for (const r of connected) measure(r, 0);

  const rowY: number[] = [];
  rowHeight.forEach((height, d) => {
    rowY[d] = d === 0 ? ORIGIN.y : (rowY[d - 1] ?? 0) + (rowHeight[d - 1] ?? 0) / 2 + RANK_SEP + height / 2;
  });

  const place = (id: string, centerX: number) => {
    positions.set(id, round({ x: centerX, y: rowY[depthOf.get(id) ?? 0] ?? ORIGIN.y }));
    const kids = children.get(id) ?? [];
    const only = kids[0];
    if (leans && kids.length === 1 && only) {
      place(only.id, centerX + loneShift(only));
      return;
    }
    let left = centerX - childMid(kids);
    for (const child of kids) {
      const r = reachOf(child.id);
      place(child.id, left + r.left);
      left += span(r);
    }
  };
  let cursor = ORIGIN.x;
  for (const root of connected) {
    const r = reachOf(root);
    place(root, cursor + r.left);
    cursor += span(r) + NODE_SEP;
  }

  gridLayout(lonely.map((id) => byId.get(id)).filter((n): n is LayoutNode => n !== undefined), positions, connected.length > 0 ? rightEdgeOf(positions, byId) : null);
  placeContainers(containers, edges, positions);
  return positions;
}

// ------------------------------------------------------------------ layered (Sugiyama-lite)
/** Edges of a DFS that close a cycle, in input order: ignored for ranking. */
export function backEdges(ids: readonly string[], edges: readonly LayoutEdge[]): Set<LayoutEdge> {
  const outgoing = new Map<string, LayoutEdge[]>();
  for (const e of edges) outgoing.set(e.source, [...(outgoing.get(e.source) ?? []), e]);
  const state = new Map<string, "open" | "done">();
  const back = new Set<LayoutEdge>();
  const hasIncoming = new Set(edges.map((e) => e.target));
  const starts = [...ids.filter((id) => !hasIncoming.has(id)), ...ids];
  for (const start of starts) {
    if (state.has(start)) continue;
    const stack: { id: string; next: number }[] = [{ id: start, next: 0 }];
    state.set(start, "open");
    while (stack.length > 0) {
      const top = stack[stack.length - 1];
      if (!top) break;
      const out = outgoing.get(top.id) ?? [];
      const edge = out[top.next++];
      if (!edge) {
        state.set(top.id, "done");
        stack.pop();
        continue;
      }
      const seen = state.get(edge.target);
      if (seen === "open") back.add(edge);
      else if (seen === undefined) {
        state.set(edge.target, "open");
        stack.push({ id: edge.target, next: 0 });
      }
    }
  }
  return back;
}

/** Longest-path ranks over the forward (non-back) edges. */
export function longestPathRanks(ids: readonly string[], edges: readonly LayoutEdge[]): Map<string, number> {
  const back = backEdges(ids, edges);
  const forward = edges.filter((e) => !back.has(e));
  const rank = new Map(ids.map((id) => [id, 0]));
  // Forward edges form a DAG, so ranks settle within |V| relaxation passes.
  for (let passes = ids.length; passes > 0; passes--) {
    let changed = false;
    for (const e of forward) {
      const next = (rank.get(e.source) ?? 0) + 1;
      if (next > (rank.get(e.target) ?? 0)) {
        rank.set(e.target, next);
        changed = true;
      }
    }
    if (!changed) break;
  }
  return rank;
}

/**
 * The backbone of a layered layout: links oriented from the roots (reversed for
 * parent-pointer forests), the linked nodes with their longest-path ranks, and the
 * 0-degree nodes, which get no rank.
 */
function layering(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], topology: Pick<Topology, "containers" | "reversed">) {
  const { containers, backbone } = split(nodes, topology);
  const ids = new Set(backbone.map((n) => n.id));
  const links = simpleEdges(ids, edges).map((e) => (topology.reversed ? { ...e, source: e.target, target: e.source } : e));
  const touched = new Set(links.flatMap((e) => [e.source, e.target]));
  const connected = backbone.filter((n) => touched.has(n.id));
  const isolated = backbone.filter((n) => !touched.has(n.id));
  return { containers, links, connected, isolated, ranks: longestPathRanks(connected.map((n) => n.id), links) };
}

/** Rank (layer index) of every linked backbone node in `layeredLayout`. */
export function layeredRanks(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], topology: Pick<Topology, "containers" | "reversed">): Map<string, number> {
  return layering(nodes, edges, topology).ranks;
}

/**
 * Layered top-down layout for DAGs and logical graphs: cycle breaking, longest-path
 * ranks, barycentre ordering within a layer, and a right-hand grid for 0-degree
 * vertices, so a convergent edge (`2 → 1`) never collapses nodes into one spot.
 * Edges that skip layers are bent around the ranks between them (`edgeBends.ts`).
 */
export function layeredLayout(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], topology: Pick<Topology, "containers" | "reversed">): Positions {
  const positions: Positions = new Map();
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const { containers, links, connected, isolated, ranks } = layering(nodes, edges, topology);
  const layers: string[][] = [];
  for (const n of connected) (layers[ranks.get(n.id) ?? 0] ??= []).push(n.id);

  const parents = new Map<string, string[]>();
  for (const e of links) parents.set(e.target, [...(parents.get(e.target) ?? []), e.source]);
  const order = new Map<string, number>();
  layers.forEach((layer, r) => {
    if (r > 0) {
      const barycentre = (id: string) => {
        const ps = (parents.get(id) ?? []).filter((p) => (ranks.get(p) ?? 0) < r);
        return ps.length === 0 ? Number.POSITIVE_INFINITY : ps.reduce((s, p) => s + (order.get(p) ?? 0), 0) / ps.length;
      };
      layer.sort((a, b) => lexicographic([barycentre(a)], [barycentre(b)]) || naturalCompare(a, b));
    }
    layer.forEach((id, i) => order.set(id, i));
  });

  const rankSep = links.some((e) => e.label.trim() !== "") ? RANK_SEP + LABEL_RANK_PAD : RANK_SEP;
  let y = ORIGIN.y;
  const widths = layers.map((layer) => layer.reduce((s, id) => s + (byId.get(id)?.width ?? 0), 0) + NODE_SEP * 2 * Math.max(0, layer.length - 1));
  const center = ORIGIN.x + Math.max(0, ...widths) / 2;
  layers.forEach((layer, r) => {
    const tallest = Math.max(...layer.map((id) => byId.get(id)?.height ?? 0));
    let left = center - (widths[r] ?? 0) / 2;
    layer.forEach((id, i) => {
      const w = byId.get(id)?.width ?? 0;
      const stagger = layer.length >= 3 && i % 2 === 1 ? 24 : 0;
      positions.set(id, round({ x: left + w / 2, y: y + tallest / 2 + stagger }));
      left += w + NODE_SEP * 2;
    });
    y += tallest + rankSep;
  });

  gridLayout(isolated, positions, connected.length > 0 ? rightEdgeOf(positions, byId) : null);
  placeContainers(containers, edges, positions);
  return positions;
}

// ------------------------------------------------------------------ list lanes
/**
 * Linked lists as horizontal lanes. A walk starts at a node nothing points at one-way
 * (or at a chain end for doubly linked lists), preferring stack-pointed nodes, then the
 * lowest address (allocation order), and keeps following the same field it left by.
 * Lanes reached from a container are ordered by the container slot (`adj[3]`).
 */
export function chainOrder(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], laneRank?: ReadonlyMap<string, number>): string[][] {
  const ids = new Set(nodes.map((n) => n.id));
  const links = simpleEdges(ids, edges);
  const mutual = mutualPairs(links);
  const oneWayTargets = new Set(links.filter((e) => !mutual.has(e.source < e.target ? `${e.source}|${e.target}` : `${e.target}|${e.source}`)).map((e) => e.target));
  const neighbours = new Map<string, Set<string>>(nodes.map((n) => [n.id, new Set<string>()]));
  for (const e of links) {
    neighbours.get(e.source)?.add(e.target);
    neighbours.get(e.target)?.add(e.source);
  }
  const outgoing = new Map<string, LayoutEdge[]>();
  for (const e of links) outgoing.set(e.source, [...(outgoing.get(e.source) ?? []), e]);

  const address = (id: string) => (/^0x[0-9a-f]+$/i.test(id) ? Number.parseInt(id, 16) : Number.POSITIVE_INFINITY);
  const score = (n: LayoutNode) => [laneRank?.get(n.id) ?? Number.POSITIVE_INFINITY, oneWayTargets.has(n.id) ? 1 : 0, (neighbours.get(n.id)?.size ?? 0) <= 1 ? 0 : 1, n.pointers.length > 0 ? 0 : 1, address(n.id)];
  const starts = nodes
    .map((n, i) => ({ n, i, s: score(n) }))
    .sort((a, b) => lexicographic(a.s, b.s) || a.i - b.i)
    .map(({ n }) => n.id);

  const visited = new Set<string>();
  const chains: string[][] = [];
  for (const start of starts) {
    if (visited.has(start)) continue;
    const chain: string[] = [];
    let current: string | undefined = start;
    let via: string | null = null;
    while (current !== undefined && !visited.has(current)) {
      visited.add(current);
      chain.push(current);
      const out: LayoutEdge[] = (outgoing.get(current) ?? []).filter((e) => !visited.has(e.target));
      const next: LayoutEdge | undefined = out.find((e) => e.label === via) ?? out[0];
      if (next) {
        via = next.label;
        current = next.target;
      } else {
        current = [...(neighbours.get(current) ?? [])].find((id) => !visited.has(id));
      }
    }
    chains.push(chain);
  }
  return chains;
}

export function laneLayout(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], topology: Pick<Topology, "containers">): Positions {
  const positions: Positions = new Map();
  const { containers, backbone } = split(nodes, topology);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const laneRank = new Map<string, number>();
  for (const c of containers) {
    edges
      .filter((e) => e.source === c.id)
      .forEach((e, i) => {
        if (!laneRank.has(e.target)) laneRank.set(e.target, Number(/\[(\d+)\]$/.exec(e.label)?.[1] ?? i));
      });
  }
  let top = ORIGIN.y;
  for (const chain of chainOrder(backbone, edges, laneRank)) {
    const tallest = Math.max(...chain.map((id) => byId.get(id)?.height ?? 0));
    let x = ORIGIN.x;
    chain.forEach((id, i) => {
      const w = byId.get(id)?.width ?? 0;
      if (i > 0) x += ((byId.get(chain[i - 1] ?? "")?.width ?? 0) + w) / 2 + RANK_SEP;
      positions.set(id, round({ x, y: top + tallest / 2 }));
    });
    top += tallest + NODE_SEP * 1.5;
  }
  placeContainers(containers, edges, positions);
  return positions;
}

// ------------------------------------------------------------------ ring
/** Walk order around a ring, starting at a stack-pointed node, following its first field. */
export function cycleOrder(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[]): string[] {
  return chainOrder(nodes, edges).flat();
}

export function ringLayout(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], topology: Pick<Topology, "containers">): Positions {
  const positions: Positions = new Map();
  const { containers, backbone } = split(nodes, topology);
  const ordered = cycleOrder(backbone, edges);
  const count = ordered.length;
  const widest = Math.max(0, ...backbone.map((n) => n.width));
  const chord = widest + RANK_SEP;
  const radius = count <= 1 ? 0 : count === 2 ? chord / 2 + 40 : Math.max(chord / 2 + 40, Math.round(chord / (2 * Math.sin(Math.PI / count))));
  const center = { x: ORIGIN.x + radius, y: ORIGIN.y + radius };
  ordered.forEach((id, i) => {
    const angle = (2 * Math.PI * i) / Math.max(1, count) - Math.PI / 2;
    positions.set(id, round({ x: center.x + radius * Math.cos(angle), y: center.y + radius * Math.sin(angle) }));
  });
  placeContainers(containers, edges, positions);
  return positions;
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
