import { describe, expect, it } from "vitest";
import { snapshot } from "../../test/builders";
import { heapNode, link, topologyOf, viewOf } from "../../test/graphFixtures";
import { buildViewGraph } from "./graphModel";
import { detectTopology, findContainers, isDirectedAcyclic, mutualPairs, type TopoNode } from "./topology";

function node(id: string, overrides: Partial<TopoNode> = {}): TopoNode {
  return { id, kind: "struct", typeName: "struct T", pointers: [], selfRefs: ["link"], nullSelfRefs: 0, ...overrides };
}

const e = (source: string, target: string) => ({ source, target });

describe("detectTopology on recorded traces", () => {
  it("recognises an AVL tree as a binary tree", () => {
    expect(topologyOf(viewOf("avl_tree"))).toMatchObject({ kind: "tree", binary: true, reversed: false, containers: [] });
  });

  it("keeps a rotating AVL tree a tree while two slots share the rotated node", () => {
    // Inside rotate_left: the new subtree root already links to x while the
    // caller's slot still points at x until the call returns.
    const graph = viewOf("avl_rotation_diamond");
    const shared = graph.edges.map((e) => e.target).filter((t, i, all) => all.indexOf(t) !== i);
    expect(shared).toHaveLength(1);
    expect(topologyOf(graph)).toMatchObject({ kind: "tree", binary: true });
  });

  it("treats a lone child of a binary node as a degenerate tree, not a list", () => {
    expect(topologyOf(viewOf("avl_lone_left"))).toMatchObject({ kind: "tree", binary: true });
  });

  it("recognises circular and doubly linked lists", () => {
    expect(topologyOf(viewOf("circular_ring")).kind).toBe("circular-list");
    expect(topologyOf(viewOf("doubly_list")).kind).toBe("doubly-list");
    expect(topologyOf(viewOf("uaf_free_step")).kind).toBe("linear-list");
  });

  it("separates a graph header from its adjacency chains", () => {
    const topology = topologyOf(viewOf("dijkstra_physical"));
    expect(topology.containers).toEqual(["0x405010"]);
    expect(topology.kind).toBe("linear-list");
  });

  it("recognises DSU parent-pointer forests in both views", () => {
    expect(topologyOf(viewOf("dsu_node_table", "physical"))).toMatchObject({ kind: "forest", reversed: true });
    expect(topologyOf(viewOf("dsu_node_table", "logical"))).toMatchObject({ kind: "forest", reversed: true });
    expect(topologyOf(viewOf("dsu_parent_array", "physical"))).toMatchObject({ kind: "forest", reversed: true });
  });

  it("recognises the weighted Dijkstra graph as a DAG with a convergent edge", () => {
    expect(topologyOf(viewOf("dijkstra_active_edge", "logical")).kind).toBe("dag");
  });
});

describe("detectTopology on edge cases", () => {
  it("handles empty, single and unlinked inputs", () => {
    expect(detectTopology([], []).kind).toBe("empty");
    expect(detectTopology([node("a")], []).kind).toBe("single");
    expect(detectTopology([node("a"), node("b")], [e("a", "a")]).kind).toBe("isolated");
  });

  it("calls a directed cycle with branching a cyclic graph", () => {
    const nodes = ["a", "b", "c", "d"].map((id) => node(id));
    expect(detectTopology(nodes, [e("a", "b"), e("b", "c"), e("c", "a"), e("a", "d")]).kind).toBe("graph");
  });

  it("recognises a ring of two through every self-referential field", () => {
    expect(detectTopology([node("a"), node("b")], [e("a", "b"), e("b", "a")]).kind).toBe("circular-list");
  });

  it("reads two-slot chains with mutual links as doubly linked lists from three nodes on", () => {
    const two = (id: string) => node(id, { selfRefs: ["s0", "s1"], nullSelfRefs: 1 });
    // Two binary nodes linked both ways are ambiguous: the tree reading wins.
    expect(detectTopology([two("a"), two("b")], [e("a", "b"), e("b", "a")])).toMatchObject({ kind: "tree", binary: true });
    const mid = node("m", { selfRefs: ["s0", "s1"], nullSelfRefs: 0 });
    expect(detectTopology([two("a"), mid, two("c")], [e("a", "m"), e("m", "a"), e("m", "c"), e("c", "m")])).toMatchObject({ kind: "doubly-list", binary: true });
  });

  it("trusts the backend's forest proof for small parent chains", () => {
    const vertices = ["v0", "v1", "v2"].map((id) => node(id, { kind: "vertex", selfRefs: [] }));
    expect(detectTopology(vertices, [e("v1", "v0")]).kind).toBe("linear-list");
    expect(detectTopology(vertices, [e("v1", "v0")], { forest: true })).toMatchObject({ kind: "forest", reversed: true });
    const slots = ["i0", "i1"].map((id) => node(id, { kind: "index", selfRefs: [] }));
    expect(detectTopology(slots, [e("i1", "i0")]).kind).toBe("forest");
  });

  it("reads binary-typed DAGs (tree rotations) as trees, but not vertex DAGs", () => {
    const nodes = ["z", "y", "x", "w"].map((id) => node(id, { selfRefs: ["s0", "s1"], nullSelfRefs: 1 }));
    expect(detectTopology(nodes, [e("z", "y"), e("x", "y"), e("z", "x"), e("y", "w")])).toMatchObject({ kind: "tree", binary: true });
    const vertices = ["a", "b", "c"].map((id) => node(id, { kind: "vertex", selfRefs: [] }));
    expect(detectTopology(vertices, [e("a", "b"), e("a", "c"), e("c", "b")])).toMatchObject({ kind: "dag", binary: false });
  });

  it("calls a tree with parent back-pointers a tree", () => {
    const nodes = ["r", "x", "y"].map((id) => node(id, { selfRefs: ["left", "right", "up"] }));
    expect(detectTopology(nodes, [e("r", "x"), e("x", "r"), e("r", "y"), e("y", "r")]).kind).toBe("tree");
  });

  it("calls convergent one-way edges with branching a DAG", () => {
    const nodes = ["a", "b", "c", "d", "f"].map((id) => node(id, { kind: "vertex", selfRefs: [] }));
    expect(detectTopology(nodes, [e("a", "c"), e("b", "c"), e("c", "d"), e("c", "f")]).kind).toBe("dag");
  });

  it("does not treat vertices or self-referential structs as containers", () => {
    const vertices = [node("h", { kind: "vertex", selfRefs: [] }), node("a")];
    expect(findContainers(vertices, [e("h", "a")])).toEqual([]);
    expect(findContainers([node("h", { selfRefs: [] }), node("a")], [e("h", "a")])).toEqual(["h"]);
    expect(findContainers([node("h", { selfRefs: [] }), node("a", { selfRefs: [] })], [e("h", "a")])).toEqual([]);
  });

  it("finds mutual pairs and directed cycles", () => {
    expect([...mutualPairs([e("a", "b"), e("b", "a"), e("b", "c")])]).toEqual(["a|b"]);
    expect(isDirectedAcyclic(["a", "b"], [e("a", "b")])).toBe(true);
    expect(isDirectedAcyclic(["a", "b"], [e("a", "b"), e("b", "a")])).toBe(false);
  });

  it("works on view models built from arbitrary frames", () => {
    const frame = snapshot(1, { graph: { nodes: [heapNode("0x1", { pointers: ["head"] }), heapNode("0x2"), heapNode("0x3")], edges: [link("0x1", "0x2"), link("0x2", "0x3")], logical_graph: null } });
    const graph = buildViewGraph({ frame, history: [], requested: null });
    expect(detectTopology(graph.nodes, graph.edges).kind).toBe("linear-list");
  });
});

describe("convergent pointers", () => {
  const diamond = [e("r", "a"), e("r", "b"), e("a", "c"), e("b", "c")];
  const ids = ["r", "a", "b", "c"];

  it("reads a diamond of binary-typed nodes as a tree being rewired", () => {
    const nodes = ids.map((id) => node(id, { selfRefs: ["lo", "hi"] }));
    expect(detectTopology(nodes, diamond).kind).toBe("tree");
    expect(detectTopology(nodes, [e("a", "c"), e("b", "c")]).kind).toBe("tree");
  });

  it("keeps a diamond of other nodes a DAG", () => {
    const nodes = ids.map((id) => node(id, { selfRefs: ["x", "y", "z"] }));
    expect(detectTopology(nodes, diamond).kind).toBe("dag");
  });

  it("never reads a directed cycle of binary nodes as a tree", () => {
    const nodes = ["a", "b", "c"].map((id) => node(id, { selfRefs: ["lo", "hi"] }));
    expect(detectTopology(nodes, [e("a", "b"), e("b", "c"), e("c", "a")]).kind).toBe("circular-list");
  });
});
