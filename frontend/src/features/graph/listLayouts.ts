/**
 * Linked-list layouts: horizontal lanes that follow each walk, and the perimeter ring
 * for circular lists.
 */
import type { Topology } from "./topology";
import { mutualPairs, simpleEdges } from "./topology";
import { lexicographic, NODE_SEP, ORIGIN, placeContainers, RANK_SEP, round, split, type LayoutEdge, type LayoutNode, type Positions } from "./layoutGeometry";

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
