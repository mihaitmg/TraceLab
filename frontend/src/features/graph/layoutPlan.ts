/**
 * Layout of a whole `ViewGraph`. A single connected structure takes the global strategy
 * unchanged. Several independent structures (lone cards included) are laid out one by one, each with the strategy its own topology calls for (or the
 * manual override), and then packed into disjoint boxes (`packing.ts`), so the edges of
 * one never cross another. Organic components settle with a headless `cose` run here,
 * so the packed positions are final.
 */
import cytoscape from "cytoscape";
import { COSE_OPTIONS } from "./cyRenderer";
import { computeBends, NO_BENDS, type Bends } from "./edgeBends";
import { layoutInput, type ViewGraph } from "./graphModel";
import { chooseStrategy, computePositions, separate, type LayoutEdge, type LayoutMode, type LayoutNode, type Positions, type Strategy } from "./layouts";
import { componentExtent, orderComponents, packOffsets, translate, weakComponents, type Arrangement, type Extent } from "./packing";
import { detectTopology, simpleEdges, type Topology } from "./topology";

export interface PlannedComponent {
  ids: string[];
  strategy: Strategy;
  /** Box after packing, badge reserve included. */
  extent: Extent;
}

export interface LayoutPlan {
  positions: Positions;
  bends: Bends;
  /** Components were laid out and packed one by one: `positions` are final. */
  packed: boolean;
  /** Packed components in placement order (empty on the single-structure path). */
  components: PlannedComponent[];
}

/** Settled organic components kept across steps; least recently used dropped first. */
const ORGANIC_CACHE_LIMIT = 64;
const organicCache = new Map<string, Positions>();

/**
 * Everything `cose` and the guard read, in order: card sizes, seed, and links. With
 * `randomize: false` the result is a function of exactly these inputs.
 */
function organicKey(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], seed: Positions): string {
  const cards = nodes.map((n) => {
    const p = seed.get(n.id);
    return [n.id, n.width, n.height, p?.x ?? null, p?.y ?? null];
  });
  return JSON.stringify([cards, edges.map((e) => [e.source, e.target])]);
}

function copyPositions(positions: Positions): Positions {
  return new Map([...positions].map(([id, p]) => [id, { ...p }]));
}

/**
 * `cose` from the lane seed on a headless core, then the anti-overlap guard. An
 * unchanged component (same cards, links and seed) reuses its settled positions instead
 * of stalling the main thread on another synchronous `cose` run.
 */
export function organicPositions(nodes: readonly LayoutNode[], edges: readonly LayoutEdge[], seed: Positions): Positions {
  const links = simpleEdges(new Set(nodes.map((n) => n.id)), edges);
  const key = organicKey(nodes, links, seed);
  const cached = organicCache.get(key);
  if (cached) {
    organicCache.delete(key);
    organicCache.set(key, cached);
    return copyPositions(cached);
  }
  const settled = settleOrganic(nodes, links, seed);
  organicCache.set(key, settled);
  if (organicCache.size > ORGANIC_CACHE_LIMIT) {
    const oldest = organicCache.keys().next().value;
    if (oldest !== undefined) organicCache.delete(oldest);
  }
  return copyPositions(settled);
}

function settleOrganic(nodes: readonly LayoutNode[], links: readonly LayoutEdge[], seed: Positions): Positions {
  const cy = cytoscape({
    headless: true,
    styleEnabled: true,
    style: [{ selector: "node", style: { shape: "rectangle", width: "data(width)", height: "data(height)" } }],
  });
  try {
    cy.add(nodes.map((n) => ({ group: "nodes" as const, data: { id: n.id, width: n.width, height: n.height }, position: { ...(seed.get(n.id) ?? { x: 0, y: 0 }) } })));
    cy.add(links.map((e, i) => ({ group: "edges" as const, data: { id: `e${String(i)}`, source: e.source, target: e.target } })));
    cy.layout(COSE_OPTIONS).run();
    return separate(new Map(cy.nodes().map((n) => [n.id(), { ...n.position() }])), new Map(nodes.map((n) => [n.id, n])));
  } finally {
    cy.destroy();
  }
}

export function planLayout(graph: ViewGraph, topology: Topology, strategy: Strategy, mode: LayoutMode): LayoutPlan {
  const { nodes, edges } = layoutInput(graph);
  const components = orderComponents(weakComponents(nodes, edges), edges);
  if (components.length <= 1) {
    const positions = computePositions(strategy, nodes, edges, topology);
    return { positions, bends: computeBends(strategy, nodes, edges, topology, positions), packed: false, components: [] };
  }

  const owner = new Map<string, number>();
  components.forEach((ids, i) => {
    for (const id of ids) owner.set(id, i);
  });
  const parts = components.map((ids, i) => {
    const own = (id: string) => owner.get(id) === i;
    const partNodes = nodes.filter((n) => own(n.id));
    const partEdges = edges.filter((e) => own(e.source));
    const partTopology = detectTopology(
      graph.nodes.filter((n) => own(n.id)),
      graph.edges.filter((e) => own(e.source)),
      // Part of a parent-pointer forest is still one: a two-node chain is not a list.
      { forest: graph.isForest || topology.reversed },
    );
    const partStrategy = chooseStrategy(graph.view, partTopology, mode);
    const seed = computePositions(partStrategy, partNodes, partEdges, partTopology);
    const positions = partStrategy === "organic" && ids.length > 1 ? organicPositions(partNodes, partEdges, seed) : seed;
    const bends = computeBends(partStrategy, partNodes, partEdges, partTopology, positions);
    return { ids, strategy: partStrategy, positions, bends, extent: componentExtent(partNodes, partEdges, positions, bends), singleton: ids.length === 1 };
  });

  // Trees read side by side, like the roots of one forest; anything else stacks.
  const arrangement: Arrangement = parts.some((p) => !p.singleton) && parts.every((p) => p.singleton || p.strategy === "tree") ? "row" : "column";
  const offsets = packOffsets(parts, arrangement);
  const positions: Positions = new Map();
  const bends = new Map<string, number>();
  const placed = parts.map((part, i) => {
    const by = offsets[i] ?? { x: 0, y: 0 };
    for (const [id, p] of part.positions) positions.set(id, { x: Math.round(p.x + by.x), y: Math.round(p.y + by.y) });
    for (const [key, bend] of part.bends) bends.set(key, bend);
    return { ids: part.ids, strategy: part.strategy, extent: translate(part.extent, by) };
  });
  return { positions, bends: bends.size > 0 ? bends : NO_BENDS, packed: true, components: placed };
}
