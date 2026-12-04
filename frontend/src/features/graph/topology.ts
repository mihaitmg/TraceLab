/**
 * Topology classification of the drawn graph, from pointer structure only.
 *
 * Nothing here looks at struct, field or variable names. Shapes are told apart by
 * degrees, mutual pointer pairs, cycles, and how many self-referential fields a node
 * type declares (two for a binary tree node, two mutual links for a doubly linked list).
 */

export interface TopoNode {
  id: string;
  kind: "struct" | "vertex" | "index";
  typeName: string;
  pointers: readonly string[];
  selfRefs: readonly string[];
  nullSelfRefs: number;
}

export interface TopoEdge {
  source: string;
  target: string;
}

export type TopologyKind =
  | "empty"
  | "single"
  | "isolated"
  | "linear-list"
  | "doubly-list"
  | "circular-list"
  | "tree"
  | "forest"
  | "dag"
  | "graph";

export interface Topology {
  kind: TopologyKind;
  /**
   * Header structs that only point into the structure (`struct Graph { Edge *adj[N]; }`):
   * laid out beside it rather than inside it.
   */
  containers: string[];
  /** Edges run child → parent (parent-pointer forest): roots are the targets. */
  reversed: boolean;
  /** Every struct declares exactly two self-referential slots: in a tree drawing a lone child keeps its side. */
  binary: boolean;
}

export const TOPOLOGY_LABELS: Readonly<Record<TopologyKind, string>> = {
  empty: "Empty",
  single: "Single block",
  isolated: "Unlinked blocks",
  "linear-list": "Linked list",
  "doubly-list": "Doubly linked list",
  "circular-list": "Circular list",
  tree: "Tree",
  forest: "Parent-pointer forest",
  dag: "Directed acyclic graph",
  graph: "Cyclic graph",
};

function pairKey(a: string, b: string): string {
  return a < b ? `${a}|${b}` : `${b}|${a}`;
}

/** Non-self edges between known nodes, deduplicated by direction. */
export function simpleEdges<E extends TopoEdge>(nodeIds: ReadonlySet<string>, edges: readonly E[]): E[] {
  const seen = new Set<string>();
  return edges.filter((e) => {
    const key = `${e.source}>${e.target}`;
    if (e.source === e.target || !nodeIds.has(e.source) || !nodeIds.has(e.target) || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/**
 * Header structs: never pointed at, pointing only at structs of another type or at
 * self-referential ones, and declaring no self-referential field themselves.
 */
export function findContainers(nodes: readonly TopoNode[], edges: readonly TopoEdge[]): string[] {
  if (nodes.length <= 1) return [];
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const links = simpleEdges(new Set(byId.keys()), edges);
  const inDegree = new Map<string, number>();
  const outgoing = new Map<string, string[]>();
  for (const e of links) {
    inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1);
    outgoing.set(e.source, [...(outgoing.get(e.source) ?? []), e.target]);
  }
  const containers = nodes.filter((n) => {
    const targets = outgoing.get(n.id) ?? [];
    if (n.kind !== "struct" || n.selfRefs.length > 0 || (inDegree.get(n.id) ?? 0) > 0 || targets.length === 0) return false;
    return targets.every((t) => {
      const target = byId.get(t);
      return target !== undefined && (target.typeName !== n.typeName || target.selfRefs.length > 0);
    });
  });
  return containers.length < nodes.length ? containers.map((n) => n.id) : [];
}

export function mutualPairs(edges: readonly TopoEdge[]): Set<string> {
  const directed = new Set(edges.map((e) => `${e.source}>${e.target}`));
  const pairs = new Set<string>();
  for (const e of edges) if (directed.has(`${e.target}>${e.source}`)) pairs.add(pairKey(e.source, e.target));
  return pairs;
}

export function isDirectedAcyclic(nodeIds: readonly string[], edges: readonly TopoEdge[]): boolean {
  const inDegree = new Map(nodeIds.map((id) => [id, 0]));
  const outgoing = new Map<string, string[]>();
  for (const e of edges) {
    inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1);
    outgoing.set(e.source, [...(outgoing.get(e.source) ?? []), e.target]);
  }
  const queue = nodeIds.filter((id) => inDegree.get(id) === 0);
  let visited = 0;
  while (queue.length > 0) {
    const id = queue.shift() ?? "";
    visited++;
    for (const next of outgoing.get(id) ?? []) {
      const remaining = (inDegree.get(next) ?? 0) - 1;
      inDegree.set(next, remaining);
      if (remaining === 0) queue.push(next);
    }
  }
  return visited === nodeIds.length;
}

interface Component {
  ids: string[];
  links: number;
}

function components(ids: readonly string[], neighbours: ReadonlyMap<string, ReadonlySet<string>>): Component[] {
  const seen = new Set<string>();
  const result: Component[] = [];
  for (const start of ids) {
    if (seen.has(start)) continue;
    seen.add(start);
    const queue = [start];
    const members: string[] = [];
    let degreeSum = 0;
    while (queue.length > 0) {
      const id = queue.shift() ?? "";
      members.push(id);
      const around = neighbours.get(id) ?? new Set<string>();
      degreeSum += around.size;
      for (const next of around) {
        if (!seen.has(next)) {
          seen.add(next);
          queue.push(next);
        }
      }
    }
    result.push({ ids: members, links: degreeSum / 2 });
  }
  return result;
}

export interface TopologyHints {
  /** The backend proved a parent-pointer forest (`is_forest`, or index-slot nodes). */
  forest?: boolean;
}

export function detectTopology(nodes: readonly TopoNode[], edges: readonly TopoEdge[], hints: TopologyHints = {}): Topology {
  const base = { containers: [] as string[], reversed: false, binary: false };
  if (nodes.length === 0) return { kind: "empty", ...base };
  if (nodes.length === 1) return { kind: "single", ...base };

  const containers = findContainers(nodes, edges);
  const containerSet = new Set(containers);
  const backbone = nodes.filter((n) => !containerSet.has(n.id));
  const ids = backbone.map((n) => n.id);
  const links = simpleEdges(new Set(ids), edges);
  // Every struct declares exactly two child slots (binary tree nodes, or prev/next).
  const binaryTyped = backbone.every((n) => n.kind === "struct" && n.selfRefs.length === 2);
  const result = (kind: TopologyKind, extra: Partial<Topology> = {}): Topology => ({ ...base, containers, kind, binary: binaryTyped, ...extra });
  if (links.length === 0) return result(backbone.length === 1 ? "single" : "isolated");

  const provenForest = hints.forest === true || backbone.every((n) => n.kind === "index");
  if (provenForest && new Set(links.map((e) => e.source)).size === links.length) return result("forest", { reversed: true });

  const neighbours = new Map<string, Set<string>>(ids.map((id) => [id, new Set<string>()]));
  for (const e of links) {
    neighbours.get(e.source)?.add(e.target);
    neighbours.get(e.target)?.add(e.source);
  }
  const degree = (id: string) => neighbours.get(id)?.size ?? 0;
  const maxDegree = Math.max(...ids.map(degree));
  const mutual = mutualPairs(links);
  const comps = components(ids, neighbours);
  const cyclic = comps.filter((c) => c.links >= c.ids.length);

  if (cyclic.length > 0) {
    const rings = cyclic.every((c) => c.ids.length >= 3 && c.links === c.ids.length && c.ids.every((id) => degree(id) === 2));
    const acyclic = isDirectedAcyclic(ids, links);
    // A ring is a directed cycle; a triangle of convergent edges is a DAG.
    if (rings && maxDegree <= 2 && !acyclic) return result("circular-list");
    if (acyclic && binaryTyped) return result("tree");
    return result(acyclic ? "dag" : "graph");
  }

  // Two blocks pointing at each other through every self-referential field: a ring of two.
  if (backbone.length === 2 && mutual.size === 1 && backbone.every((n) => n.selfRefs.length > 0 && n.nullSelfRefs === 0)) {
    return result("circular-list");
  }

  const oneWay = links.filter((e) => !mutual.has(pairKey(e.source, e.target)));
  const inDegree = new Map<string, number>();
  const outDegree = new Map<string, number>();
  for (const e of oneWay) {
    inDegree.set(e.target, (inDegree.get(e.target) ?? 0) + 1);
    outDegree.set(e.source, (outDegree.get(e.source) ?? 0) + 1);
  }
  const maxIn = Math.max(0, ...inDegree.values());
  const maxOut = Math.max(0, ...outDegree.values());
  const twoSlots = backbone.some((n) => n.selfRefs.length === 2);

  if (maxIn <= 1 && maxOut <= 1 && maxDegree <= 2) {
    // Nodes with more than two self-referential fields (children plus a parent link)
    // are tree nodes even while the tree is still a path.
    const wide = backbone.some((n) => n.selfRefs.length > 2);
    // Two binary nodes linked both ways are ambiguous (a rotation step or a two-node
    // doubly linked list); the tree reading keeps a rotating tree from flipping layout.
    const ambiguousPair = backbone.length === 2 && binaryTyped && backbone.every((n) => n.nullSelfRefs > 0);
    if (mutual.size > 0 && !wide && !ambiguousPair) return result("doubly-list");
    if (ambiguousPair) return result("tree");
    // A chain of nodes that declare two child slots is a degenerate tree, not a list.
    if (twoSlots || wide) return result("tree");
    return result("linear-list");
  }
  if (maxIn <= 1) return result("tree");
  // Binary tree nodes only share a child mid-rotation: inside `rotate(x)` the new
  // subtree root already links to `x` while the caller's slot still points at `x`
  // until the call returns. The structure is still a tree being rewired.
  if (binaryTyped && isDirectedAcyclic(ids, links)) return result("tree");
  if (maxOut <= 1) return result("forest", { reversed: true });
  return result("dag");
}
