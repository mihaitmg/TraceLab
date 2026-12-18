import { describe, expect, it } from "vitest";
import { layoutInput, topologyOf, viewOf } from "../../test/graphFixtures";
import { bendKeys, computeBends, type Bends } from "./edgeBends";
import {
  MIN_RADIAL,
  backEdges,
  chainOrder,
  chooseStrategy,
  computePositions,
  cycleOrder,
  layeredLayout,
  longestPathRanks,
  separate,
  smoothStrategy,
  treeChildren,
  type LayoutEdge,
  type LayoutNode,
  type Point,
  type Positions,
  type Strategy,
} from "./layouts";
import type { Topology } from "./topology";

function topo(kind: Topology["kind"], extra: Partial<Topology> = {}): Topology {
  return { kind, containers: [], reversed: false, binary: false, ...extra };
}

function at(positions: Positions, id: string) {
  const p = positions.get(id);
  if (!p) throw new Error(`no position for ${id}`);
  return p;
}

function overlapping(positions: Positions, nodes: readonly LayoutNode[]): [string, string][] {
  const pairs: [string, string][] = [];
  for (let i = 0; i < nodes.length; i++) {
    for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i]!;
      const b = nodes[j]!;
      const pa = at(positions, a.id);
      const pb = at(positions, b.id);
      if (Math.abs(pa.x - pb.x) < (a.width + b.width) / 2 && Math.abs(pa.y - pb.y) < (a.height + b.height) / 2) pairs.push([a.id, b.id]);
    }
  }
  return pairs;
}

const box = (id: string, size = 70, pointers: string[] = []): LayoutNode => ({ id, width: size, height: size, pointers });
const edge = (source: string, target: string, label = "next", slot = 0): LayoutEdge => ({ source, target, label, slot });

describe("chooseStrategy", () => {
  it("follows the topology in auto mode", () => {
    expect(chooseStrategy("physical", topo("tree"), "auto")).toBe("tree");
    expect(chooseStrategy("physical", topo("forest"), "auto")).toBe("tree");
    expect(chooseStrategy("physical", topo("dag"), "auto")).toBe("layered");
    expect(chooseStrategy("physical", topo("linear-list"), "auto")).toBe("lanes");
    expect(chooseStrategy("physical", topo("doubly-list"), "auto")).toBe("lanes");
    expect(chooseStrategy("physical", topo("circular-list"), "auto")).toBe("ring");
    expect(chooseStrategy("physical", topo("graph"), "auto")).toBe("organic");
  });

  it("lays logical graphs out in layers", () => {
    expect(chooseStrategy("logical", topo("graph"), "auto")).toBe("layered");
    expect(chooseStrategy("logical", topo("dag"), "auto")).toBe("layered");
    expect(chooseStrategy("logical", topo("forest"), "auto")).toBe("tree");
    expect(chooseStrategy("logical", topo("linear-list"), "auto")).toBe("tree");
  });

  it("keeps rotating binary trees on the tree layout", () => {
    expect(chooseStrategy("physical", topo("dag", { binary: true }), "auto")).toBe("tree");
  });

  it("honours manual overrides", () => {
    expect(chooseStrategy("physical", topo("tree"), "organic")).toBe("organic");
    expect(chooseStrategy("logical", topo("dag"), "circular")).toBe("ring");
    expect(chooseStrategy("physical", topo("doubly-list"), "hierarchical")).toBe("tree");
    expect(chooseStrategy("physical", topo("graph"), "hierarchical")).toBe("layered");
  });
});

describe("smoothStrategy", () => {
  it("removes a one-stop blip but keeps real transitions on their step", () => {
    expect(smoothStrategy("lanes", ["tree", "tree", "tree", "tree"])).toBe("tree");
    expect(smoothStrategy("lanes", ["tree", "tree", "lanes", "lanes"])).toBe("lanes");
    expect(smoothStrategy("tree", ["tree", "tree", "lanes", "lanes"])).toBe("tree");
  });

  it("keeps the current strategy on ties and without neighbours", () => {
    expect(smoothStrategy("ring", [])).toBe("ring");
    expect(smoothStrategy("ring", ["tree"])).toBe("ring");
  });
});

describe("treeLayout", () => {
  it("draws the AVL tree top-down with left and right children on their sides", () => {
    const graph = viewOf("avl_tree");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("tree", nodes, edges, topologyOf(graph));
    for (const e of edges) {
      expect(at(positions, e.source).y).toBeLessThan(at(positions, e.target).y);
      if (e.label === "left") expect(at(positions, e.target).x).toBeLessThan(at(positions, e.source).x);
      if (e.label === "right") expect(at(positions, e.target).x).toBeGreaterThan(at(positions, e.source).x);
    }
    expect(overlapping(positions, nodes)).toEqual([]);
  });

  it("keeps depth rows aligned", () => {
    const graph = viewOf("avl_tree");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("tree", nodes, edges, topologyOf(graph));
    // 0x405030 and 0x405070 are both children of the root.
    expect(at(positions, "0x405030").y).toBe(at(positions, "0x405070").y);
  });

  it("puts a lone left child on the left", () => {
    const graph = viewOf("avl_lone_left");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("tree", nodes, edges, topologyOf(graph));
    expect(at(positions, "0x405030").x).toBeLessThan(at(positions, "0x405010").x);
  });

  it("draws parent-pointer forests root-up with singletons in a right-hand grid", () => {
    const graph = viewOf("dsu_node_table", "logical");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("tree", nodes, edges, topologyOf(graph));
    // A root's self-parent loop is drawn but never ranks or places a node.
    const links = edges.filter((e) => e.source !== e.target);
    expect(links.length).toBeLessThan(edges.length);
    expect(computePositions("tree", nodes, links, topologyOf(graph))).toEqual(positions);
    for (const e of links) expect(at(positions, e.target).y).toBeLessThan(at(positions, e.source).y);
    const touched = new Set(links.flatMap((e) => [e.source, e.target]));
    const connectedRight = Math.max(...[...touched].map((id) => at(positions, id).x));
    for (const n of nodes.filter((v) => !touched.has(v.id))) expect(at(positions, n.id).x).toBeGreaterThan(connectedRight);
    expect(overlapping(positions, nodes)).toEqual([]);
  });

  const binaryTree = topo("tree", { binary: true });
  const subtreeSpan = (positions: Positions, nodes: readonly LayoutNode[], ids: readonly string[]) => {
    const xs = ids.flatMap((id) => {
      const half = (nodes.find((n) => n.id === id)?.width ?? 0) / 2;
      return [at(positions, id).x - half, at(positions, id).x + half];
    });
    return { left: Math.min(...xs), right: Math.max(...xs) };
  };

  it("keeps the inner grandchildren of the BST 50 / 30 / 70 / 40 / 60 apart", () => {
    // 50 -> 30 (left), 50 -> 70 (right), 30 -> 40 (right), 70 -> 60 (left).
    const nodes = ["50", "30", "70", "40", "60"].map((id) => box(id, 120));
    const edges = [edge("50", "30", "left", 0), edge("50", "70", "right", 1), edge("30", "40", "right", 1), edge("70", "60", "left", 0)];
    const positions = computePositions("tree", nodes, edges, binaryTree);
    expect(overlapping(positions, nodes)).toEqual([]);
    expect(subtreeSpan(positions, nodes, ["30", "40"]).right).toBeLessThanOrEqual(subtreeSpan(positions, nodes, ["70", "60"]).left);
    expect(at(positions, "40").x).toBeGreaterThan(at(positions, "30").x);
    expect(at(positions, "60").x).toBeLessThan(at(positions, "70").x);
  });

  /** Binary search tree from an insertion order: left on slot 0, right on slot 1. */
  const bst = (keys: readonly number[]) => {
    const edges: LayoutEdge[] = [];
    const left = new Map<number, number>();
    const right = new Map<number, number>();
    const [root, ...rest] = keys;
    for (const key of rest) {
      let at = root!;
      for (;;) {
        const side = key < at ? left : right;
        const next = side.get(at);
        if (next === undefined) {
          side.set(at, key);
          edges.push(side === left ? edge(String(at), String(key), "left", 0) : edge(String(at), String(key), "right", 1));
          break;
        }
        at = next;
      }
    }
    return { nodes: keys.map((k) => box(String(k), 120)), edges };
  };
  const expectOrderedBst = (positions: Positions, nodes: readonly LayoutNode[], edges: readonly LayoutEdge[]) => {
    expect(overlapping(positions, nodes)).toEqual([]);
    for (const e of edges) {
      if (e.label === "left") expect(at(positions, e.target).x).toBeLessThan(at(positions, e.source).x);
      if (e.label === "right") expect(at(positions, e.target).x).toBeGreaterThan(at(positions, e.source).x);
    }
    // In-order keys read left to right.
    const xs = [...nodes].sort((a, b) => Number(a.id) - Number(b.id)).map((n) => at(positions, n.id).x);
    expect(xs).toEqual([...xs].sort((a, b) => a - b));
  };

  it.each([
    ["LL-heavy", [50, 40, 60, 30, 20]],
    ["RR-heavy", [50, 40, 60, 70, 80]],
    ["inner grandchildren", [50, 30, 70, 40, 60]],
  ])("keeps a %s BST's children on their own side of the parent", (_name, keys) => {
    const { nodes, edges } = bst(keys);
    const positions = computePositions("tree", nodes, edges, binaryTree);
    expectOrderedBst(positions, nodes, edges);
  });

  it("centres a lone child under its parent in a reversed (parent-pointer) forest", () => {
    // A slot in a reversed forest is an edge index, not a left/right field: no side to lean to.
    const nodes = ["root", "kid", "a", "b"].map((id) => box(id, 120));
    const edges = [edge("a", "root", "up", 0), edge("kid", "a", "up", 0), edge("b", "root", "up", 0)];
    const positions = computePositions("tree", nodes, edges, topo("forest", { reversed: true, binary: true }));
    expect(at(positions, "kid").x).toBe(at(positions, "a").x);
    expect(overlapping(positions, nodes)).toEqual([]);
  });

  it("keeps wide single-child chains inside their own subtree", () => {
    const left = ["a", "a1", "a2", "a3"];
    const right = ["b", "b1", "b2", "b3"];
    const nodes = ["r", ...left, ...right].map((id) => box(id, 120));
    const chain = (ids: string[], label: string, slot: number) => ids.slice(1).map((id, i) => edge(ids[i]!, id, label, slot));
    const edges = [edge("r", "a", "left", 0), edge("r", "b", "right", 1), ...chain(left, "right", 1), ...chain(right, "left", 0)];
    const positions = computePositions("tree", nodes, edges, binaryTree);
    expect(overlapping(positions, nodes)).toEqual([]);
    expect(subtreeSpan(positions, nodes, left).right).toBeLessThanOrEqual(subtreeSpan(positions, nodes, right).left);
    for (const e of edges) {
      if (e.label === "left") expect(at(positions, e.target).x).toBeLessThan(at(positions, e.source).x);
      if (e.label === "right") expect(at(positions, e.target).x).toBeGreaterThan(at(positions, e.source).x);
    }
  });

  it("orients children from the roots and ignores back links", () => {
    const { roots, children } = treeChildren([box("r", 70, ["root"]), box("a"), box("b")], [edge("r", "a", "right", 1), edge("r", "b", "left", 0), edge("a", "r", "up", 2)], false);
    expect(roots).toEqual(["r"]);
    expect(children.get("r")?.map((c) => c.id)).toEqual(["b", "a"]);
  });
});

describe("layeredLayout", () => {
  it("ranks by longest path so a convergent edge pushes its target down", () => {
    const ranks = longestPathRanks(["0", "1", "2"], [edge("0", "1"), edge("0", "2"), edge("2", "1")]);
    expect(Object.fromEntries(ranks)).toEqual({ "0": 0, "1": 2, "2": 1 });
  });

  it("breaks cycles before ranking", () => {
    const edges = [edge("a", "b"), edge("b", "c"), edge("c", "a")];
    expect([...backEdges(["a", "b", "c"], edges)]).toEqual([edges[2]]);
    expect(Object.fromEntries(longestPathRanks(["a", "b", "c"], edges))).toEqual({ a: 0, b: 1, c: 2 });
  });

  it("never collapses Dijkstra vertices into one spot", () => {
    const graph = viewOf("dijkstra_active_edge", "logical");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("layered", nodes, edges, topologyOf(graph));
    expect(overlapping(positions, nodes)).toEqual([]);
    expect(at(positions, "vertex-0").y).toBeLessThan(at(positions, "vertex-1").y);
    expect(at(positions, "vertex-2").y).toBeLessThan(at(positions, "vertex-1").y);
  });

  it("parks 0-degree vertices in a grid right of the connected part", () => {
    const nodes = ["0", "1", "2", "3", "4"].map((id) => box(id));
    const positions = layeredLayout(nodes, [edge("0", "1"), edge("1", "2")], topo("dag"));
    const right = Math.max(...["0", "1", "2"].map((id) => at(positions, id).x));
    expect(at(positions, "3").x).toBeGreaterThan(right);
    expect(at(positions, "4").x).toBeGreaterThan(right);
    expect(overlapping(positions, nodes)).toEqual([]);
  });
});

describe("layered skip-layer edges", () => {
  const weighted = (source: string, target: string, weight: number) => edge(source, target, `weight: ${String(weight)}`);
  /** The showcase graph at step 88: every longest-path layer holds one vertex (0, 2, 1, 3, 4). */
  const showcase = {
    nodes: ["vertex-0", "vertex-1", "vertex-2", "vertex-3", "vertex-4"].map((id) => box(id)),
    edges: [weighted("vertex-0", "vertex-2", 1), weighted("vertex-0", "vertex-1", 4), weighted("vertex-1", "vertex-3", 5), weighted("vertex-2", "vertex-3", 8), weighted("vertex-2", "vertex-1", 2), weighted("vertex-3", "vertex-4", 3)],
  };
  const column = (ids: string[]) => ids.map((id) => box(id));
  const chain = (ids: string[]) => ids.slice(1).map((id, i) => edge(ids[i]!, id));

  function bendOf(bends: Bends, edges: readonly LayoutEdge[], index: number): number {
    return bends.get(bendKeys(edges)[index] ?? "") ?? 0;
  }

  /**
   * The edge as Cytoscape draws a single-point `unbundled-bezier`: a quadratic from the
   * source boundary to the target boundary whose control point sits `bend` along the
   * normal (-uy, ux) through the chord's midpoint.
   */
  function curve(positions: Positions, nodes: readonly LayoutNode[], e: LayoutEdge, bend: number): Point[] {
    const size = (id: string) => nodes.find((n) => n.id === id)!;
    const from = at(positions, e.source);
    const to = at(positions, e.target);
    const length = Math.hypot(to.x - from.x, to.y - from.y);
    const u = { x: (to.x - from.x) / length, y: (to.y - from.y) / length };
    const extent = (id: string) => (Math.abs(u.x) * size(id).width + Math.abs(u.y) * size(id).height) / 2;
    const p0 = { x: from.x + u.x * extent(e.source), y: from.y + u.y * extent(e.source) };
    const p2 = { x: to.x - u.x * extent(e.target), y: to.y - u.y * extent(e.target) };
    const control = { x: (p0.x + p2.x) / 2 - u.y * bend, y: (p0.y + p2.y) / 2 + u.x * bend };
    return Array.from({ length: 41 }, (_, k) => {
      const t = k / 40;
      return { x: (1 - t) ** 2 * p0.x + 2 * t * (1 - t) * control.x + t ** 2 * p2.x, y: (1 - t) ** 2 * p0.y + 2 * t * (1 - t) * control.y + t ** 2 * p2.y };
    });
  }

  /** Closest approach of the drawn edge to the box of any node other than its endpoints. */
  function clearance(positions: Positions, nodes: readonly LayoutNode[], e: LayoutEdge, bend: number): number {
    let closest = Number.POSITIVE_INFINITY;
    for (const p of curve(positions, nodes, e, bend)) {
      for (const n of nodes) {
        if (n.id === e.source || n.id === e.target) continue;
        const c = at(positions, n.id);
        const dx = Math.max(0, Math.abs(p.x - c.x) - n.width / 2);
        const dy = Math.max(0, Math.abs(p.y - c.y) - n.height / 2);
        closest = Math.min(closest, Math.hypot(dx, dy));
      }
    }
    return closest;
  }

  /** Screen side (-1 left, 1 right) of the curve's apex relative to its chord. */
  function side(positions: Positions, nodes: readonly LayoutNode[], e: LayoutEdge, bend: number): number {
    const points = curve(positions, nodes, e, bend);
    const apex = points[20]!;
    const chordX = (points[0]!.x + points[40]!.x) / 2;
    return Math.sign(apex.x - chordX);
  }

  it("stacks a one-vertex-per-layer DAG in one column and arcs its skip edges around it on alternating sides", () => {
    const { nodes, edges } = showcase;
    const positions = layeredLayout(nodes, edges, topo("dag"));
    expect(new Set(nodes.map((n) => at(positions, n.id).x)).size).toBe(1);
    // Straight, every skip edge would run through the vertex between its layers.
    expect(clearance(positions, nodes, edges[1]!, 0)).toBe(0);
    expect(clearance(positions, nodes, edges[3]!, 0)).toBe(0);

    const bends = computeBends("layered", nodes, edges, topo("dag"), positions);
    for (const adjacent of [0, 2, 4, 5]) expect(bendOf(bends, edges, adjacent)).toBe(0);
    for (const skip of [1, 3]) expect(clearance(positions, nodes, edges[skip]!, bendOf(bends, edges, skip))).toBeGreaterThanOrEqual(20);
    const sides = [1, 3].map((skip) => side(positions, nodes, edges[skip]!, bendOf(bends, edges, skip)));
    expect(sides.map(Math.abs)).toEqual([1, 1]);
    expect(sides[0]).toBe(-sides[1]!);
  });

  it("widens the arc with the number of layers an edge skips", () => {
    const ids = ["a", "b", "c", "d", "e"];
    const nodes = column(ids);
    const edges = [...chain(ids), edge("a", "c"), edge("a", "e")];
    const positions = layeredLayout(nodes, edges, topo("dag"));
    const bends = computeBends("layered", nodes, edges, topo("dag"), positions);
    const short = bendOf(bends, edges, 4);
    const long = bendOf(bends, edges, 5);
    expect(Math.abs(long)).toBeGreaterThan(Math.abs(short));
    expect(clearance(positions, nodes, edges[4]!, short)).toBeGreaterThanOrEqual(20);
    expect(clearance(positions, nodes, edges[5]!, long)).toBeGreaterThanOrEqual(20);
  });

  it("alternates screen sides for upward back edges too", () => {
    const ids = ["a", "b", "c", "d"];
    const nodes = column(ids);
    // `d → b` closes a cycle: it is drawn upwards, against the ranking.
    const edges = [...chain(ids), edge("a", "c"), edge("d", "b")];
    const positions = layeredLayout(nodes, edges, topo("graph"));
    const bends = computeBends("layered", nodes, edges, topo("graph"), positions);
    expect(clearance(positions, nodes, edges[3]!, bendOf(bends, edges, 3))).toBeGreaterThanOrEqual(20);
    expect(clearance(positions, nodes, edges[4]!, bendOf(bends, edges, 4))).toBeGreaterThanOrEqual(20);
    expect(side(positions, nodes, edges[3]!, bendOf(bends, edges, 3))).toBe(-side(positions, nodes, edges[4]!, bendOf(bends, edges, 4)));
  });

  it("keeps parallel skip edges on separate arcs", () => {
    const nodes = column(["a", "b", "c"]);
    const edges = [edge("a", "b"), edge("b", "c"), edge("a", "c", "first"), edge("a", "c", "second")];
    const positions = layeredLayout(nodes, edges, topo("dag"));
    const bends = computeBends("layered", nodes, edges, topo("dag"), positions);
    expect(bendKeys(edges)[2]).not.toBe(bendKeys(edges)[3]);
    expect(bendOf(bends, edges, 2)).not.toBe(0);
    expect(bendOf(bends, edges, 3)).not.toBe(0);
    expect(bendOf(bends, edges, 2)).not.toBe(bendOf(bends, edges, 3));
  });

  it("leaves adjacent-layer edges and every other strategy straight", () => {
    const ids = ["a", "b", "c"];
    const nodes = column(ids);
    expect(computeBends("layered", nodes, chain(ids), topo("dag"), layeredLayout(nodes, chain(ids), topo("dag"))).size).toBe(0);
    const { nodes: vertices, edges } = showcase;
    for (const strategy of ["tree", "lanes", "ring", "organic"] satisfies Strategy[]) {
      expect(computeBends(strategy, vertices, edges, topo("dag"), computePositions(strategy, vertices, edges, topo("dag"))).size).toBe(0);
    }
  });

  it("leaves extra room between layers for edge labels", () => {
    const ids = ["0", "1", "2"];
    const nodes = column(ids);
    const plain = layeredLayout(nodes, ids.slice(1).map((id, i) => edge(ids[i]!, id, "")), topo("dag"));
    const labelled = layeredLayout(nodes, ids.slice(1).map((id, i) => weighted(ids[i]!, id, i)), topo("dag"));
    const gap = (positions: Positions) => at(positions, "1").y - at(positions, "0").y;
    expect(gap(labelled)).toBeGreaterThan(gap(plain));
    expect(overlapping(labelled, nodes)).toEqual([]);
  });
});

describe("laneLayout", () => {
  it("draws a doubly linked list as one lane in next-order", () => {
    const graph = viewOf("doubly_list");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("lanes", nodes, edges, topologyOf(graph));
    const order = ["0x405010", "0x405030", "0x405050", "0x405070"];
    expect(new Set(order.map((id) => at(positions, id).y)).size).toBe(1);
    for (let i = 1; i < order.length; i++) expect(at(positions, order[i]!).x).toBeGreaterThan(at(positions, order[i - 1]!).x);
  });

  it("puts the graph header left of its adjacency lanes, ordered by slot", () => {
    const graph = viewOf("dijkstra_physical");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("lanes", nodes, edges, topologyOf(graph));
    const header = at(positions, "0x405010");
    const heads = ["0x405080", "0x4050c0", "0x4050e0", "0x405100"];
    for (const id of heads) expect(at(positions, id).x).toBeGreaterThan(header.x);
    for (let i = 1; i < heads.length; i++) expect(at(positions, heads[i]!).y).toBeGreaterThan(at(positions, heads[i - 1]!).y);
    expect(at(positions, "0x405060").y).toBe(at(positions, "0x405080").y);
    expect(overlapping(positions, nodes)).toEqual([]);
  });

  it("starts singly linked chains at the node nothing points at", () => {
    expect(chainOrder([box("c"), box("b"), box("a")], [edge("a", "b"), edge("b", "c")])).toEqual([["a", "b", "c"]]);
  });
});

describe("ringLayout", () => {
  it("orders the circular list around a ring starting at the pointed head", () => {
    const graph = viewOf("circular_ring");
    const { nodes, edges } = layoutInput(graph);
    expect(cycleOrder(nodes, edges)).toEqual(["0x405010", "0x405030", "0x405050", "0x405070", "0x405090"]);
    const positions = computePositions("ring", nodes, edges, topologyOf(graph));
    const points = nodes.map((n) => at(positions, n.id));
    const cx = points.reduce((s, p) => s + p.x, 0) / points.length;
    const cy = points.reduce((s, p) => s + p.y, 0) / points.length;
    const radii = points.map((p) => Math.hypot(p.x - cx, p.y - cy));
    expect(Math.max(...radii) - Math.min(...radii)).toBeLessThan(3);
    expect(at(positions, "0x405010").y).toBe(Math.min(...points.map((p) => p.y)));
    expect(overlapping(positions, nodes)).toEqual([]);
  });
});

describe("separate", () => {
  const sizes = (ids: string[], size = 70) => new Map(ids.map((id) => [id, { width: size, height: size }]));

  it("pushes overlapping nodes to at least the radial minimum", () => {
    const result = separate(new Map([["a", { x: 0, y: 0 }], ["b", { x: 30, y: 10 }]]), sizes(["a", "b"]));
    expect(Math.hypot(at(result, "b").x - at(result, "a").x, at(result, "b").y - at(result, "a").y)).toBeGreaterThanOrEqual(MIN_RADIAL - 1);
  });

  it("separates coincident nodes deterministically", () => {
    const start = new Map([["a", { x: 5, y: 5 }], ["b", { x: 5, y: 5 }], ["c", { x: 5, y: 5 }]]);
    const first = separate(start, sizes(["a", "b", "c"]));
    expect(separate(start, sizes(["a", "b", "c"]))).toEqual(first);
    expect(overlapping(first, ["a", "b", "c"].map((id) => box(id)))).toEqual([]);
  });

  it("clears wide cards, not just their centres", () => {
    const result = separate(new Map([["a", { x: 0, y: 0 }], ["b", { x: 160, y: 0 }]]), sizes(["a", "b"], 220));
    expect(Math.abs(at(result, "b").x - at(result, "a").x)).toBeGreaterThanOrEqual(220);
  });

  it("leaves well-separated nodes alone", () => {
    const start = new Map([["a", { x: 0, y: 0 }], ["b", { x: 400, y: 0 }]]);
    expect(separate(start, sizes(["a", "b"]))).toEqual(start);
  });
});
