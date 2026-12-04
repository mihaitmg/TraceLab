import cytoscape, { type Core } from "cytoscape";
import { afterEach, describe, expect, it, vi } from "vitest";
import { snapshot } from "../../test/builders";
import { heapNode, link, viewOf } from "../../test/graphFixtures";
import { GRAPH_STYLESHEET } from "./cyStyles";
import { MAX_FIT_ZOOM, badgeAnchors, edgeData, fitCamera, nodeData, reconcile, runLayout } from "./cyRenderer";
import { buildViewGraph, layoutInput } from "./graphModel";
import { pointerText, releaseTag, statusText } from "./graphText";
import { computePositions } from "./layouts";
import { detectTopology } from "./topology";

let cy: Core | null = null;

function headless(): Core {
  cy = cytoscape({ headless: true, styleEnabled: true });
  return cy;
}

afterEach(() => {
  cy?.destroy();
  cy = null;
});

function physical(nodes: ReturnType<typeof heapNode>[], edges: ReturnType<typeof link>[]) {
  return buildViewGraph({ frame: snapshot(1, { graph: { nodes, edges, logical_graph: null } }), history: [], requested: "physical" });
}

describe("stylesheet", () => {
  it("is accepted by Cytoscape without warnings and styles every element state", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const core = cytoscape({ headless: true, styleEnabled: true, style: GRAPH_STYLESHEET });
    cy = core;
    reconcile(core, viewOf("avl_free_step"), () => ({ x: 0, y: 0 }));
    reconcile(core, viewOf("dijkstra_active_edge", "logical"), () => ({ x: 0, y: 0 }));
    expect(warn).not.toHaveBeenCalled();
    const active = core.edges("[?active]").first();
    expect(active.style("line-color")).toBe("rgb(245,158,11)");
    expect(active.style("target-distance-from-node")).toBe("3px");
    expect(active.style("target-arrow-shape")).toBe("triangle");
    expect(core.nodes("[?vertex]").first().style("shape")).toBe("ellipse");
    warn.mockRestore();
  });
});

describe("element data", () => {
  it("flags vertices, freed blocks and retained blocks", () => {
    const vertex = viewOf("dijkstra_active_edge", "logical").nodes[0]!;
    expect(nodeData(vertex)).toMatchObject({ vertex: true, released: false, width: 70, height: 70 });
    const freed = viewOf("avl_free_step").nodes.find((n) => n.release)!;
    expect(nodeData(freed)).toMatchObject({ vertex: false, released: true });
  });

  it("marks the metric badge only on the bound active edge", () => {
    const graph = viewOf("dijkstra_active_edge", "logical");
    const data = graph.edges.map((e) => edgeData(e, true));
    expect(data.filter((d) => d.active)).toHaveLength(1);
    expect(data.filter((d) => d.metric)).toHaveLength(1);
    expect(data.every((d) => d.logical)).toBe(true);
    expect(data[0]).toMatchObject({ labelX: graph.edges[0]!.labelOffset.x, labelY: graph.edges[0]!.labelOffset.y });
  });
});

describe("reconcile", () => {
  it("adds elements at the computed positions", () => {
    const core = headless();
    const graph = viewOf("avl_tree");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("tree", nodes, edges, detectTopology(graph.nodes, graph.edges));
    const result = reconcile(core, graph, (id) => positions.get(id));
    expect(result.added).toHaveLength(graph.nodes.length);
    expect(core.nodes()).toHaveLength(graph.nodes.length);
    expect(core.edges()).toHaveLength(graph.edges.length);
    expect(core.getElementById("0x405010").position()).toEqual(positions.get("0x405010"));
  });

  it("updates surviving nodes in place without moving them", () => {
    const core = headless();
    reconcile(core, physical([heapNode("0x1", { pointers: ["head"] }), heapNode("0x2")], [link("0x1", "0x2")]), () => ({ x: 10, y: 20 }));
    core.getElementById("0x1").position({ x: 333, y: 444 });
    const before = String(core.getElementById("0x1").data("image"));
    const next = physical([heapNode("0x1", { fields: { value: 99, link: "0x2" } }), heapNode("0x2")], [link("0x1", "0x2")]);
    const result = reconcile(core, next, () => ({ x: 0, y: 0 }));
    expect(result).toEqual({ added: [], removed: [] });
    expect(core.getElementById("0x1").position()).toEqual({ x: 333, y: 444 });
    expect(String(core.getElementById("0x1").data("image"))).not.toBe(before);
  });

  it("removes vanished nodes and edges", () => {
    const core = headless();
    reconcile(core, physical([heapNode("0x1"), heapNode("0x2"), heapNode("0x3")], [link("0x1", "0x2"), link("0x2", "0x3")]), () => undefined);
    const result = reconcile(core, physical([heapNode("0x1"), heapNode("0x2")], [link("0x1", "0x2")]), () => undefined);
    expect(result.removed).toEqual(["0x3"]);
    expect(core.edges().map((e) => e.id())).toEqual(["0x1->0x2:link#0"]);
  });

  it("keeps a stable canvas across recorded steps of one structure", () => {
    const core = headless();
    reconcile(core, viewOf("uaf_free_step"), () => ({ x: 1, y: 1 }));
    const result = reconcile(core, viewOf("uaf_after_free"), () => ({ x: 2, y: 2 }));
    expect(result).toEqual({ added: [], removed: [] });
  });
});

describe("layout and camera", () => {
  it("applies deterministic positions, keeping dragged nodes pinned", () => {
    const core = headless();
    const graph = viewOf("doubly_list");
    reconcile(core, graph, () => ({ x: 0, y: 0 }));
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("lanes", nodes, edges, detectTopology(graph.nodes, graph.edges));
    let done = false;
    runLayout(core, { strategy: "lanes", positions, pinned: new Map([["0x405070", { x: -500, y: -500 }]]), animate: false, onDone: () => (done = true) });
    expect(done).toBe(true);
    expect(core.getElementById("0x405010").position()).toEqual(positions.get("0x405010"));
    expect(core.getElementById("0x405070").position()).toEqual({ x: -500, y: -500 });
  });

  it("never zooms in past the readable maximum when fitting", () => {
    const core = headless();
    reconcile(core, physical([heapNode("0x1")], []), () => ({ x: 0, y: 0 }));
    fitCamera(core);
    expect(core.zoom()).toBeLessThanOrEqual(MAX_FIT_ZOOM);
    expect(badgeAnchors(core).has("0x1")).toBe(true);
  });
});

describe("overlay text", () => {
  it("tags freed blocks by release path and dangling state", () => {
    expect(releaseTag(null, false)).toBeNull();
    expect(releaseTag("free", false)).toBe("[FREED]");
    expect(releaseTag("free", true)).toBe("[FREED · DANGLING]");
    expect(releaseTag("tcache", true)).toBe("[TCACHE · DANGLING]");
  });

  it("points badges down at their node unless the backend already drew an arrow", () => {
    expect(pointerText("head")).toBe("head ↓");
    expect(pointerText("e→")).toBe("e→");
  });

  it("explains how a block was released", () => {
    const freed = viewOf("avl_free_step").nodes.find((n) => n.release)!;
    expect(statusText(freed)).toBe("Freed by free(node)");
    expect(statusText({ release: "tcache", retained: false, raw: freed.raw })).toContain("tcache");
    expect(statusText({ release: null, retained: true, raw: freed.raw })).toContain("grace");
    expect(statusText({ release: null, retained: false, raw: freed.raw })).toBe("");
  });
});
