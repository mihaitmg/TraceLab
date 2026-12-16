import { describe, expect, it } from "vitest";
import { snapshot } from "../../test/builders";
import { heapNode, link, viewOf } from "../../test/graphFixtures";
import { buildViewGraph, type ViewGraph } from "./graphModel";
import { inspectNode, lifecycleOf, nodeName } from "./nodeInspection";

function nodeOf(graph: ViewGraph, id: string) {
  const node = graph.nodes.find((n) => n.id === id);
  if (!node) throw new Error(`missing node ${id}`);
  return node;
}

describe("lifecycle state", () => {
  it("names every release path and adds the dangling state", () => {
    expect(lifecycleOf({ release: null, dangling: false })).toEqual(["LIVE"]);
    expect(lifecycleOf({ release: "free", dangling: false })).toEqual(["FREED"]);
    expect(lifecycleOf({ release: "free", dangling: true })).toEqual(["FREED", "DANGLING"]);
    expect(lifecycleOf({ release: "tcache", dangling: true })).toEqual(["TCACHE", "DANGLING"]);
  });

  it("lifecycleOf reports LEAKED", () => {
    expect(lifecycleOf({ release: null, dangling: false, leaked: true })).toEqual(["LEAKED"]);
  });
});

describe("allocation and loss sites", () => {
  it("inspection lists allocation and loss sites", () => {
    const leaked = heapNode("0x4052a0", {
      status: "leaked",
      allocation: { line: 13, function: "make_link", size: 16, step: 4 },
      leak: { line: 30, function: "main", step: 12, kind: "definite", holder: "chain" },
    });
    const live = heapNode("0x4052c0", { allocation: { line: 13, function: "make_link", size: 16, step: 5 } });
    const graph = buildViewGraph({ frame: snapshot(12, { graph: { nodes: [leaked, live], edges: [], logical_graph: null } }), history: [], requested: "physical" });
    const info = inspectNode(nodeOf(graph, "0x4052a0"), graph);
    expect(info.states).toEqual(["LEAKED"]);
    expect(info.origin).toEqual({ text: "Allocated at line 13 in make_link() · 16 B · step 4", line: 13 });
    expect(info.loss).toEqual({ text: "Lost at line 30 in main() · step 12 · last held by chain", line: 30 });
    const other = inspectNode(nodeOf(graph, "0x4052c0"), graph);
    expect(other.origin?.text).toBe("Allocated at line 13 in make_link() · 16 B · step 5");
    expect(other.loss).toBeNull();
    expect(inspectNode(nodeOf(viewOf("avl_tree"), "0x405010"), viewOf("avl_tree")).origin).toBeNull();
  });

  it("a block lost before the recording window opened has no loss site to link", () => {
    const leaked = heapNode("0x4052a0", { status: "leaked", leak: { line: 0, function: "", step: 0, kind: "definite", holder: "" } });
    const graph = buildViewGraph({ frame: snapshot(12, { graph: { nodes: [leaked], edges: [], logical_graph: null } }), history: [], requested: "physical" });
    expect(inspectNode(nodeOf(graph, "0x4052a0"), graph).loss).toEqual({ text: "Lost before the recording window opened", line: null });
  });

  it("a loss site without a line is named but not linked", () => {
    const leaked = heapNode("0x4052a0", { status: "leaked", leak: { line: 0, function: "free_all", step: 7, kind: "indirect", holder: null } });
    const graph = buildViewGraph({ frame: snapshot(12, { graph: { nodes: [leaked], edges: [], logical_graph: null } }), history: [], requested: "physical" });
    expect(inspectNode(nodeOf(graph, "0x4052a0"), graph).loss).toEqual({ text: "Lost at an unknown line · step 7", line: null });
  });

  it("an allocation site without a line (a library ran the allocation) is no link", () => {
    const block = heapNode("0x4052a0", { allocation: { line: 0, function: "", size: 8, step: 3 } });
    const graph = buildViewGraph({ frame: snapshot(3, { graph: { nodes: [block], edges: [], logical_graph: null } }), history: [], requested: "physical" });
    expect(inspectNode(nodeOf(graph, "0x4052a0"), graph).origin).toEqual({ text: "Allocated at an unknown line · 8 B · step 3", line: null });
  });
});

describe("struct blocks", () => {
  const graph = viewOf("avl_tree");

  it("shows the full address, the DWARF type and every field", () => {
    const info = inspectNode(nodeOf(graph, "0x405010"), graph);
    expect(info.heading).toBe("0x405010");
    expect(info.address).toBe("0x405010");
    expect(info.typeName).toBe(nodeOf(graph, "0x405010").raw.c_type);
    expect(info.states).toEqual(["LIVE"]);
    expect(info.fields.map((f) => f.key)).toEqual(["key", "height", "left", "right"]);
    expect(info.locals).toEqual(["node", "root"]);
  });

  it("lists the struct fields that point at the block", () => {
    const info = inspectNode(nodeOf(graph, "0x405030"), graph);
    expect(info.incoming).toEqual([{ sourceId: "0x405010", source: "0x405010", field: "left", active: false, fromReleased: false }]);
  });

  it("resolves pointer fields to drawn nodes and grounds NULL", () => {
    const info = inspectNode(nodeOf(graph, "0x405010"), graph);
    const left = info.fields.find((f) => f.key === "left");
    expect(left?.targetId).toBe("0x405030");
    expect(info.fields.find((f) => f.key === "key")?.targetId).toBeNull();
    const leaf = inspectNode(nodeOf(graph, "0x4050f0"), graph);
    expect(leaf.fields.find((f) => f.key === "right")).toMatchObject({ kind: "null", targetId: null });
  });

  it("matches pointer values to node ids regardless of zero padding", () => {
    const padded = buildViewGraph({
      frame: snapshot(1, { graph: { nodes: [heapNode("0x405010", { fields: { value: 1, link: "0x0000405020" } }), heapNode("0x405020")], edges: [link("0x405010", "0x405020")], logical_graph: null } }),
      history: [],
      requested: "physical",
    });
    expect(inspectNode(nodeOf(padded, "0x405010"), padded).fields.find((f) => f.key === "link")?.targetId).toBe("0x405020");
  });

  it("reports a freed block that a local still points at as dangling", () => {
    const freedGraph = viewOf("uaf_after_free");
    const info = inspectNode(nodeOf(freedGraph, "0x405030"), freedGraph);
    expect(info.states).toEqual(["FREED", "DANGLING"]);
    expect(info.note).toBe("Freed by free(gone)");
    expect(info.locals).toEqual(["gone"]);
  });

  it("marks references stored inside freed blocks", () => {
    const freedGraph = viewOf("uaf_after_free");
    const info = inspectNode(nodeOf(freedGraph, "0x405010"), freedGraph);
    expect(info.incoming).toEqual([expect.objectContaining({ sourceId: "0x405030", field: "next", fromReleased: true })]);
  });
});

describe("logical vertices", () => {
  const graph = viewOf("dijkstra_active_edge", "logical");

  it("names the vertex instead of an address", () => {
    const vertex = nodeOf(graph, "vertex-3");
    const info = inspectNode(vertex, graph);
    expect(nodeName(vertex)).toBe("Node 3");
    expect(info).toMatchObject({ heading: "Node 3", address: null, typeName: "logical vertex", states: ["LIVE"] });
    expect(info.fields.map((f) => [f.key, f.value])).toEqual([
      ["vertex", "3"],
      ["dist", "9"],
    ]);
  });

  it("uses the real edge labels for incoming edges and flags the active one", () => {
    const info = inspectNode(nodeOf(graph, "vertex-3"), graph);
    expect(info.incoming.map((r) => [r.source, r.field, r.active])).toEqual([
      ["Node 1", expect.stringContaining("weight: 5"), true],
      ["Node 2", "weight: 8", false],
    ]);
  });
});
