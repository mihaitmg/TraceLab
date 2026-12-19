/**
 * Tidy top-down tree layout: children oriented from the roots (reversed for
 * parent-pointer forests), subtree reaches, and aligned depth rows.
 */
import type { Topology } from "./topology";
import { mutualPairs, simpleEdges } from "./topology";
import { gridLayout, naturalCompare, NODE_SEP, ORIGIN, placeContainers, RANK_SEP, rightEdgeOf, round, split, type LayoutEdge, type LayoutNode, type Positions } from "./layoutGeometry";

/** Stack-pointed nodes first, then input order: where walks and trees start. */
function byPointers(nodes: readonly LayoutNode[]): LayoutNode[] {
  return nodes.map((n, i) => ({ n, i })).sort((a, b) => Math.sign(b.n.pointers.length) - Math.sign(a.n.pointers.length) || a.i - b.i).map(({ n }) => n);
}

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
