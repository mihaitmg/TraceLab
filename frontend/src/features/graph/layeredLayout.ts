/**
 * Layered (Sugiyama-lite) layout for DAGs and logical graphs: cycle breaking,
 * longest-path ranks and barycentre ordering within a layer.
 */
import type { Topology } from "./topology";
import { simpleEdges } from "./topology";
import { gridLayout, lexicographic, naturalCompare, NODE_SEP, ORIGIN, placeContainers, RANK_SEP, rightEdgeOf, round, split, type LayoutEdge, type LayoutNode, type Positions } from "./layoutGeometry";

/**
 * Extra gap between layered ranks when edges carry labels: a label drawn along an edge
 * between two ranks must clear both nodes and the pointer badges above the lower one.
 */
const LABEL_RANK_PAD = 40;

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
