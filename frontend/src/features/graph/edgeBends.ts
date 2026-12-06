/**
 * Routing for edges that skip layers in the layered layout. Longest-path ranking can put
 * every node of a DAG on one vertical line (one node per layer), so an edge from rank r
 * to rank r + k (k > 1) drawn straight runs through the nodes between them. Such an edge
 * becomes a single-point `unbundled-bezier` whose control point is pushed just far enough
 * aside for the arc to clear every node of the ranks in between, so the push grows with
 * the number of layers skipped. Each edge takes the side that needs the smaller push;
 * when both need the same (a one-node-per-layer column) the sides alternate, so
 * overlapping skip edges arc on opposite sides. Every other strategy draws edges straight.
 */
import { layeredRanks, type LayoutEdge, type LayoutNode, type Point, type Positions, type Strategy } from "./layouts";
import type { Topology } from "./topology";

/**
 * Signed control-point distance (Cytoscape `control-point-distances`, along the normal
 * (-uy, ux) of the source → target direction u) per `bendKeys` key. A missing key is a
 * straight edge.
 */
export type Bends = ReadonlyMap<string, number>;

export const NO_BENDS: Bends = new Map();

/** Room between a bent edge and the nodes it arcs around: its label sits on the arc. */
const CLEARANCE = 28;
/** Further push for each additional bent edge between the same two nodes. */
const PARALLEL_STEP = 45;
/** Chord fraction an obstacle's near end is clamped to (at most a 10x push over its centre). */
const MIN_FRACTION = 0.05;

/** Key of every edge: its direction plus its ordinal among the edges with that direction. */
export function bendKeys(edges: readonly { source: string; target: string }[]): string[] {
  const seen = new Map<string, number>();
  return edges.map((e) => {
    const direction = `${e.source}>${e.target}`;
    const ordinal = seen.get(direction) ?? 0;
    seen.set(direction, ordinal + 1);
    return `${direction}#${String(ordinal)}`;
  });
}

interface Box {
  center: Point;
  width: number;
  height: number;
}

/** Half the extent of `box` along the unit direction `d`. */
function halfExtent(box: Box, d: Point): number {
  return (Math.abs(d.x) * box.width + Math.abs(d.y) * box.height) / 2;
}

/**
 * Share of the push a quadratic arc reaches at the chord fraction `t`; kept inside the
 * chord, where an obstacle overlapping a node boundary could never be cleared.
 */
function arcReach(t: number): number {
  const inside = Math.min(Math.max(t, MIN_FRACTION), 1 - MIN_FRACTION);
  return 2 * inside * (1 - inside);
}

/**
 * Smallest push towards `side` (-1 left, 1 right on screen) of the control point on the
 * perpendicular bisector of the chord Cytoscape bends (between the two node boundaries)
 * for which the arc clears every obstacle by `CLEARANCE`. At the chord fraction t a
 * quadratic arc lies 2t(1 - t) of that push away from the chord, least at the obstacle's
 * end nearer a chord end, so every obstacle the arc still touches pushes it out past
 * that end. Returns the push and the normal sign that turns it into a Cytoscape distance.
 */
function arcPush(from: Box, to: Box, obstacles: readonly Box[], side: -1 | 1): { push: number; sign: -1 | 1 } {
  const length = Math.hypot(to.center.x - from.center.x, to.center.y - from.center.y);
  const u = { x: (to.center.x - from.center.x) / length, y: (to.center.y - from.center.y) / length };
  const start = { x: from.center.x + u.x * halfExtent(from, u), y: from.center.y + u.y * halfExtent(from, u) };
  const span = length - halfExtent(from, u) - halfExtent(to, u);
  // Cytoscape's normal (-uy, ux), flipped when it points to the other side of the screen.
  const sign = Math.sign(-u.y) === side ? 1 : -1;
  const n = { x: -u.y * sign, y: u.x * sign };
  let push = 0;
  if (!(span > 0)) return { push, sign };
  for (let pass = 0; pass <= obstacles.length; pass++) {
    let moved = false;
    for (const o of obstacles) {
      const rx = o.center.x - start.x;
      const ry = o.center.y - start.y;
      const t = (rx * u.x + ry * u.y) / span;
      if (t <= 0 || t >= 1) continue;
      const reach = Math.min(arcReach(t - halfExtent(o, u) / span), arcReach(t + halfExtent(o, u) / span));
      const across = rx * n.x + ry * n.y;
      const half = halfExtent(o, n) + CLEARANCE;
      if (Math.abs(reach * push - across) < half - 0.5) {
        push = (across + half) / reach;
        moved = true;
      }
    }
    if (!moved) break;
  }
  return { push, sign };
}

/** Bends of the edges drawn by `strategy` at `positions`: only layered skip edges bend. */
export function computeBends(strategy: Strategy, nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], topology: Pick<Topology, "containers" | "reversed">, positions: Positions): Bends {
  if (strategy !== "layered") return NO_BENDS;
  const ranks = layeredRanks(nodes, edges, topology);
  const sizes = new Map(nodes.map((n) => [n.id, n]));
  const box = (id: string): Box | null => {
    const node = sizes.get(id);
    const center = positions.get(id);
    return node && center ? { center, width: node.width, height: node.height } : null;
  };
  const keys = bendKeys(edges);
  const bends = new Map<string, number>();
  const parallels = new Map<string, number>();
  let tie = 0;
  edges.forEach((e, i) => {
    const sourceRank = ranks.get(e.source);
    const targetRank = ranks.get(e.target);
    const from = box(e.source);
    const to = box(e.target);
    if (sourceRank === undefined || targetRank === undefined || !from || !to || Math.abs(targetRank - sourceRank) < 2) return;
    const low = Math.min(sourceRank, targetRank);
    const high = Math.max(sourceRank, targetRank);
    const between = [...ranks].filter(([, r]) => r > low && r < high).map(([id]) => box(id)).filter((b): b is Box => b !== null);
    const left = arcPush(from, to, between, -1);
    const right = arcPush(from, to, between, 1);
    // A skip edge that passes between the nodes of its middle ranks stays straight.
    if (left.push === 0) return;
    const leftSide = Math.abs(left.push - right.push) < 1 ? tie++ % 2 === 0 : left.push < right.push;
    const pair = e.source < e.target ? `${e.source}|${e.target}` : `${e.target}|${e.source}`;
    const ordinal = parallels.get(pair) ?? 0;
    parallels.set(pair, ordinal + 1);
    const chosen = leftSide ? left : right;
    bends.set(keys[i] ?? "", chosen.sign * (chosen.push + ordinal * PARALLEL_STEP));
  });
  return bends;
}
