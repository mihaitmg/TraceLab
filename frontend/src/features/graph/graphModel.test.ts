import { describe, expect, it } from "vitest";
import { snapshot } from "../../test/builders";
import { graphFrame, heapNode, link, topologyOf, viewOf } from "../../test/graphFixtures";
import {
  GRACE_FRAMES,
  buildViewGraph,
  drawableEdges,
  edgeLabel,
  edgeSlot,
  frameShape,
  labelOffset,
  leakOf,
  logicalPayload,
  memoryCard,
  neighbourShapes,
  releaseOf,
  resolveView,
  structureKey,
  vertexCard,
  vertexMetric,
  withGrace,
} from "./graphModel";
import { majority } from "./layouts";

describe("view selection", () => {
  it("defaults to the logical projection when the backend sent one", () => {
    expect(resolveView(null, graphFrame("dijkstra_physical"))).toBe("logical");
    expect(resolveView("physical", graphFrame("dijkstra_physical"))).toBe("physical");
  });

  it("falls back to the physical mesh when nothing can be projected", () => {
    expect(logicalPayload(graphFrame("avl_tree"))).toBeNull();
    expect(resolveView("logical", graphFrame("avl_tree"))).toBe("physical");
    expect(resolveView(null, null)).toBe("physical");
    expect(buildViewGraph({ frame: null, history: [], requested: null }).nodes).toEqual([]);
  });
});

describe("edges", () => {
  it("drops edges to unknown or null endpoints and keeps self-loops", () => {
    const ids = new Set(["a", "b"]);
    const edges = [link("a", "b"), link("a", "0x0"), link("a", "zz"), link("b", "b")];
    expect(drawableEdges(edges, ids)).toEqual([edges[0], edges[3]]);
  });

  it("draws a DSU root's self-parent edge in the logical view, labelled by its field", () => {
    const frame = snapshot(1, {
      logical_graph: { nodes: [heapNode("vertex-0", { type: "LogicalVertex", label: "Node 0 (rank: 0)" })], edges: [link("vertex-0", "vertex-0", "parent")], is_forest: true },
    });
    const [loop, ...rest] = buildViewGraph({ frame, history: [], requested: "logical" }).edges;
    expect(rest).toEqual([]);
    expect(loop).toMatchObject({ source: "vertex-0", target: "vertex-0", label: "parent", loop: true });
  });

  it("shows every vertex of a freshly initialised DSU as a root with its rank", () => {
    const graph = viewOf("dsu_roots_initialised", "logical");
    expect(graph.nodes).toHaveLength(6);
    expect(graph.edges.map((e) => [e.source, e.target, e.label, e.loop])).toEqual(graph.nodes.map((n) => [n.id, n.id, "parent", true]));
    expect(graph.nodes.map((n) => vertexMetric(n.raw))).toEqual(Array(6).fill("rank: 0"));
    expect(graph.nodes.every((n) => n.raw.fields.rank === 0 && n.raw.fields.id === n.raw.fields.vertex)).toBe(true);
    // Self-loops never count as links: the roots stay unlinked vertices for layout.
    expect(topologyOf(graph).kind).toBe("isolated");
  });

  it("keeps root loops next to the links of a joined DSU forest", () => {
    const graph = viewOf("dsu_node_table", "logical");
    const loops = graph.edges.filter((e) => e.loop).map((e) => e.source);
    expect(loops).toEqual(["vertex-0", "vertex-4"]);
    expect(graph.edges.filter((e) => !e.loop)).toHaveLength(4);
    expect(topologyOf(graph).kind).toBe("forest");
  });

  it("labels edges with the real field and the local bound to the active edge", () => {
    const graph = viewOf("dijkstra_active_edge", "logical");
    const active = graph.edges.filter((e) => e.active);
    expect(active).toHaveLength(1);
    expect(active[0]).toMatchObject({ source: "vertex-1", target: "vertex-3", label: "weight: 5 (n = 5)", metricLabel: "n = 5" });
    expect(graph.edges.find((e) => e.target === "vertex-2")?.label).toBe("weight: 1");
    expect(graph.edges.every((e) => !e.label.startsWith("w:"))).toBe(true);
    expect(edgeLabel({ label: "", active_metric_label: "w = 3" })).toBe("w = 3");
  });

  it("orders children by the source's self-referential field order", () => {
    const parent = heapNode("p", { self_ref_order: ["left", "right"] });
    expect(edgeSlot({ label: "right", field_order_idx: 7 }, parent)).toBe(1);
    expect(edgeSlot({ label: "adj[2]", field_order_idx: 2 }, parent)).toBe(2);
  });

  it("staggers labels deterministically and keeps parallel edges distinct", () => {
    expect(labelOffset("a", "b", 0)).toEqual(labelOffset("a", "b", 0));
    const offsets = Array.from({ length: 12 }, (_, i) => labelOffset("vertex-0", `vertex-${String(i)}`, i));
    expect(new Set(offsets.map((o) => `${String(o.x)},${String(o.y)}`)).size).toBeGreaterThan(3);
    const graph = buildViewGraph({ frame: snapshot(1, { graph: { nodes: [heapNode("a"), heapNode("b")], edges: [link("a", "b"), link("a", "b")], logical_graph: null } }), history: [], requested: "physical" });
    expect(new Set(graph.edges.map((e) => e.id)).size).toBe(2);
  });

  it("keeps an edge's label offset when an unrelated edge is added before it", () => {
    const nodes = ["a", "b", "c", "d", "x", "y"].map((id) => heapNode(id));
    const offsets = (edges: ReturnType<typeof link>[]) => {
      const graph = buildViewGraph({ frame: snapshot(1, { graph: { nodes, edges, logical_graph: null } }), history: [], requested: "physical" });
      return Object.fromEntries(graph.edges.map((e) => [e.id, e.labelOffset]));
    };
    const before = offsets([link("a", "b"), link("c", "d"), link("c", "d")]);
    const after = offsets([link("x", "y"), link("y", "x"), link("a", "b"), link("c", "d"), link("c", "d")]);
    for (const [id, offset] of Object.entries(before)) expect(after[id]).toEqual(offset);
    // Parallel edges between one pair still differ.
    const parallel = Object.entries(before).filter(([id]) => id.startsWith("c->d"));
    expect(parallel).toHaveLength(2);
    expect(parallel[0]![1]).not.toEqual(parallel[1]![1]);
  });
});

describe("freed blocks", () => {
  it("separates observed frees from tcache-poisoned blocks", () => {
    expect(releaseOf(heapNode("a"))).toBeNull();
    expect(releaseOf(heapNode("a", { is_freed: true, status: "freed", freed_via: "free" }))).toBe("free");
    expect(releaseOf(heapNode("a", { is_freed: true, status: "freed", freed_via: "tcache" }))).toBe("tcache");
  });

  it("keeps the block visible on the step free() runs, flagged dangling while referenced", () => {
    const freed = viewOf("avl_free_step").nodes.find((n) => n.release);
    expect(freed).toMatchObject({ id: "0x405110", release: "free", dangling: true, pointers: ["node"] });
    const edge = viewOf("avl_free_step").edges.find((e) => e.target === "0x405110");
    expect(edge?.intoReleased).toBe(true);
  });

  it("derives dangling from live references, not from the backend flag alone", () => {
    const frame = snapshot(1, {
      graph: {
        nodes: [heapNode("0x1", { is_freed: true, status: "freed", is_dangling: true, freed_via: "free" }), heapNode("0x2", { is_freed: true, status: "freed", is_dangling: true, freed_via: "free" })],
        edges: [link("0x1", "0x2")],
        logical_graph: null,
      },
    });
    const graph = buildViewGraph({ frame, history: [], requested: "physical" });
    expect(graph.nodes.map((n) => n.dangling)).toEqual([false, false]);
    expect(graph.edges[0]).toMatchObject({ fromReleased: true, intoReleased: false });
    expect(viewOf("uaf_after_free").nodes.find((n) => n.release)?.dangling).toBe(true);
  });

  it("styles tcache cards apart from freed cards", () => {
    const node = heapNode("0x9", { is_freed: true, status: "freed", freed_via: "tcache" });
    expect(memoryCard(node, { release: "tcache", retained: false, dangling: false, pointers: [] }).tone).toBe("tcache");
    expect(memoryCard(node, { release: "free", retained: false, dangling: true, pointers: [] })).toMatchObject({ tone: "freed", dangling: true, title: "0x9" });
  });
});

describe("leaked blocks", () => {
  const site = { line: 30, function: "main", step: 12, kind: "indirect" as const, holder: "chain->next" };

  it("reads the loss site of leaked nodes only", () => {
    expect(leakOf({ status: "leaked", leak: site })).toEqual(site);
    expect(leakOf({ status: "active", leak: site })).toBeNull();
    expect(leakOf({ status: "leaked", leak: null })).toBeNull();
  });

  it("draws leaked nodes with the leaked tone, tagged indirect from their loss site", () => {
    const state = { release: null, retained: false, dangling: false, pointers: [] };
    expect(memoryCard(heapNode("0x4052a0", { status: "leaked", leak: site }), state)).toMatchObject({ tone: "leaked", indirect: true });
    expect(memoryCard(heapNode("0x4052a0", { status: "leaked", leak: { ...site, kind: "definite" } }), state)).toMatchObject({ tone: "leaked", indirect: false });
    const graph = buildViewGraph({ frame: snapshot(1, { graph: { nodes: [heapNode("0x4052a0", { status: "leaked", leak: site })], edges: [], logical_graph: null } }), history: [], requested: "physical" });
    expect(graph.nodes[0]).toMatchObject({ leaked: true, leak: site });
  });
});

describe("grace window", () => {
  const graph = (nodes: ReturnType<typeof heapNode>[], edges: ReturnType<typeof link>[] = []) => ({ nodes, edges });

  it("retains a block that vanished without being freed, without its badges", () => {
    const past = graph([heapNode("0xa", { pointers: ["tmp"] }), heapNode("0xb")], [link("0xb", "0xa")]);
    const now = graph([heapNode("0xb")]);
    const result = withGrace(now, [past]);
    expect(result.nodes.map((n) => n.id)).toEqual(["0xb", "0xa"]);
    expect(result.nodes[1]?.pointers).toEqual([]);
    expect([...result.retainedNodes]).toEqual(["0xa"]);
    expect(result.edges).toHaveLength(1);
    expect(result.retainedEdges.size).toBe(1);
  });

  it("never retains a block last seen freed, and forgets after the window", () => {
    const freed = graph([heapNode("0xa", { is_freed: true, status: "freed", freed_via: "free" })]);
    expect(withGrace(graph([]), [freed]).nodes).toEqual([]);
    const old = graph([heapNode("0xc")]);
    const history = [...Array.from({ length: GRACE_FRAMES }, () => graph([])), old];
    expect(withGrace(graph([]), history).nodes).toEqual([]);
    expect(withGrace(graph([]), [graph([]), old]).nodes).toHaveLength(1);
  });

  it("prefers the nearest stop: a block freed after being live is not revived", () => {
    const freedNow = graph([heapNode("0xa", { is_freed: true, status: "freed", freed_via: "free" })]);
    const liveBefore = graph([heapNode("0xa")]);
    expect(withGrace(graph([]), [freedNow, liveBefore]).nodes).toEqual([]);
  });

  it("is applied to the physical view from the recorded history", () => {
    const now = snapshot(2, { graph: { nodes: [], edges: [], logical_graph: null } });
    const before = snapshot(1, { graph: { nodes: [heapNode("0xa", { pointers: ["p"] })], edges: [], logical_graph: null } });
    const view = buildViewGraph({ frame: now, history: [before], requested: "physical" });
    expect(view.nodes).toHaveLength(1);
    expect(view.nodes[0]).toMatchObject({ retained: true, pointers: [] });
  });
});

describe("cards and keys", () => {
  it("builds vertex cards from the backend summary", () => {
    const graph = viewOf("dijkstra_active_edge", "logical");
    const [v0, v1, , , v4] = graph.nodes.map((n) => vertexCard(n.raw, n.pointers));
    expect(v0).toEqual({ index: "0", metric: "dist: 0", tone: "finite" });
    expect(v1?.tone).toBe("pointed");
    expect(v4?.tone).toBe("idle");
    expect(vertexCard(heapNode("vertex-7", { type: "LogicalVertex", label: "Node 7", fields: {} }), []).index).toBe("7");
  });

  it("titles cards by address, or by the backend label for index slots", () => {
    const tree = viewOf("avl_tree");
    expect(tree.nodes.every((n) => n.kind === "struct")).toBe(true);
    const slots = viewOf("dsu_parent_array");
    expect(slots.nodes.every((n) => n.kind === "index")).toBe(true);
    expect(memoryCard(slots.nodes[0]!.raw, { release: null, retained: false, dangling: false, pointers: [] })).toMatchObject({ title: "Index [0]", typeName: "index" });
  });

  it("changes the structure key with the topology, not with values or labels", () => {
    const base = viewOf("dijkstra_active_edge", "logical");
    const relabelled = { ...base, edges: base.edges.map((e) => ({ ...e, label: "x" })) };
    expect(structureKey(relabelled)).toBe(structureKey(base));
    expect(structureKey({ ...base, edges: base.edges.slice(1) })).not.toBe(structureKey(base));
    expect(structureKey(viewOf("dijkstra_active_edge", "physical"))).not.toBe(structureKey(base));
  });

  it("changes the structure key when a lone tree child moves to the other slot", () => {
    const base = viewOf("avl_lone_left");
    const lone = base.edges.find((e) => e.label === "left");
    expect(lone).toBeDefined();
    const flipped = { ...base, edges: base.edges.map((e) => (e === lone ? { ...e, label: "right", slot: e.slot + 1 } : e)) };
    expect(structureKey(flipped)).not.toBe(structureKey(base));
  });
});

describe("strategy smoothing inputs", () => {
  it("computes a stop's auto strategy without building cards", () => {
    expect(frameShape(graphFrame("avl_tree"), null, "auto")).toEqual({ view: "physical", strategy: "tree", kind: "tree" });
    expect(frameShape(graphFrame("dijkstra_active_edge"), null, "auto")).toEqual({ view: "logical", strategy: "layered", kind: "dag" });
    expect(frameShape(graphFrame("doubly_list"), "physical", "auto")).toEqual({ view: "physical", strategy: "lanes", kind: "doubly-list" });
    expect(frameShape(snapshot(1), null, "auto")).toBeNull();
  });

  it("collects neighbouring stops that show the same view", () => {
    const frames = [graphFrame("avl_tree"), graphFrame("avl_lone_left"), graphFrame("doubly_list"), graphFrame("avl_tree"), snapshot(9)];
    expect(neighbourShapes(frames, 2, "physical", null, "auto").map((s) => s.strategy)).toEqual(["tree", "tree", "tree"]);
    expect(neighbourShapes(frames, 2, "logical", null, "auto")).toEqual([]);
  });

  it("settles the topology of a one-stop rotation shape from its neighbours", () => {
    const frames = ["avl_tree", "avl_rotation_diamond", "avl_rotation_pair", "avl_rotation_diamond", "avl_tree"].map(graphFrame);
    const own = frameShape(frames[2]!, null, "auto");
    expect(own?.kind).toBe("doubly-list");
    const around = neighbourShapes(frames, 2, "physical", null, "auto");
    expect(majority(own!.kind, around.map((s) => s.kind))).toBe("tree");
    expect(majority(own!.strategy, around.map((s) => s.strategy))).toBe("tree");
  });
});
