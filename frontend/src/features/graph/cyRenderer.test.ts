import cytoscape, { type BoundingBox12, type BoundingBoxOptions, type BoundingBoxWH, type Collection, type Core } from "cytoscape";
import { afterEach, describe, expect, it, vi } from "vitest";
import { snapshot } from "../../test/builders";
import { heapNode, link, viewOf } from "../../test/graphFixtures";
import { GRAPH_STYLESHEET } from "./cyStyles";
import { FIT_PADDING, MAX_FIT_ZOOM, MAX_ZOOM, MIN_ZOOM, badgeAnchors, edgeData, fitCamera, fitViewport, nodeData, reconcile, runLayout, zoomBy } from "./cyRenderer";
import { buildViewGraph, layoutInput } from "./graphModel";
import { bendKeys } from "./edgeBends";
import { badgeWidth, pointerText, releaseTag, statusText } from "./graphText";
import { computePositions } from "./layouts";
import { detectTopology } from "./topology";

let cy: Core | null = null;

function headless(): Core {
  cy = cytoscape({ headless: true, styleEnabled: true });
  return cy;
}

afterEach(() => {
  vi.restoreAllMocks();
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
    // The bound local (`weight = 3`) makes the active label long: upright, it fits between ranks.
    expect(core.edges("[?metric]").first().style("edge-text-rotation")).toBe("none");
    expect(core.edges("[!metric]").first().style("edge-text-rotation")).toBe("autorotate");
    warn.mockRestore();
  });

  it("uses literal hex colours only (canvas rendering cannot resolve CSS variables)", () => {
    const text = JSON.stringify(GRAPH_STYLESHEET);
    expect(text).not.toContain("var(");
    const colours = [...text.matchAll(/"(?:line-color|target-arrow-color|color|text-background-color|text-border-color|overlay-color)":"([^"]+)"/g)].map((m) => m[1]);
    expect(colours.length).toBeGreaterThan(5);
    for (const colour of colours) expect(colour).toMatch(/^#[0-9a-f]{6}$/i);
  });
});

describe("skip-edge bends", () => {
  it("curves bent edges as unbundled Béziers with centred labels and straightens them again", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const core = cytoscape({ headless: true, styleEnabled: true, style: GRAPH_STYLESHEET });
    cy = core;
    const graph = physical([heapNode("0x1"), heapNode("0x2"), heapNode("0x3")], [link("0x1", "0x2"), link("0x2", "0x3"), link("0x1", "0x3", "skip")]);
    const keys = bendKeys(graph.edges);
    reconcile(core, graph, () => ({ x: 0, y: 0 }), new Map([[keys[2]!, -126]]));
    const skip = core.getElementById(graph.edges[2]!.id);
    const adjacent = core.getElementById(graph.edges[0]!.id);
    expect(skip.style("curve-style")).toBe("unbundled-bezier");
    expect(skip.style("control-point-distances")).toBe("-126px");
    expect(skip.style("control-point-weights")).toBe("0.5");
    expect(skip.style("text-margin-x")).toBe("0px");
    expect(adjacent.style("curve-style")).toBe("bezier");
    expect(adjacent.style("text-margin-x")).toBe(`${String(graph.edges[0]!.labelOffset.x)}px`);

    // A later layout without bends (another strategy) draws the edge straight again.
    reconcile(core, graph, () => ({ x: 0, y: 0 }));
    expect(skip.style("curve-style")).toBe("bezier");
    expect(warn).not.toHaveBeenCalled();
  });

  it("keeps the arc of a skip edge whose label changes between layouts", () => {
    const core = cytoscape({ headless: true, styleEnabled: true, style: GRAPH_STYLESHEET });
    cy = core;
    const nodes = [heapNode("0x1"), heapNode("0x2"), heapNode("0x3")];
    const before = physical(nodes, [link("0x1", "0x2"), link("0x2", "0x3"), link("0x1", "0x3", "skip")]);
    const bends = new Map([[bendKeys(before.edges)[2]!, 90]]);
    reconcile(core, before, () => ({ x: 0, y: 0 }), bends);
    // Edge ids include the label: a renamed field is a new edge on a non-structural step.
    const after = physical(nodes, [link("0x1", "0x2"), link("0x2", "0x3"), link("0x1", "0x3", "renamed")]);
    reconcile(core, after, () => ({ x: 0, y: 0 }), bends);
    expect(after.edges[2]!.id).not.toBe(before.edges[2]!.id);
    expect(core.getElementById(after.edges[2]!.id).style("control-point-distances")).toBe("90px");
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

  it("writes nothing for an unchanged step (Cytoscape restyles on every data write)", () => {
    const core = headless();
    const graph = viewOf("avl_tree");
    reconcile(core, graph, () => ({ x: 1, y: 1 }));
    const written: string[] = [];
    core.on("data", (event) => written.push((event.target as cytoscape.SingularElementArgument).id()));
    reconcile(core, viewOf("avl_tree"), () => ({ x: 1, y: 1 }));
    expect(written).toEqual([]);
  });

  it("writes only the elements whose data changed", () => {
    const core = headless();
    reconcile(core, physical([heapNode("0x1"), heapNode("0x2")], [link("0x1", "0x2")]), () => ({ x: 1, y: 1 }));
    const written: string[] = [];
    core.on("data", (event) => written.push((event.target as cytoscape.SingularElementArgument).id()));
    reconcile(core, physical([heapNode("0x1", { fields: { value: 99, link: "0x2" } }), heapNode("0x2")], [link("0x1", "0x2")]), () => ({ x: 1, y: 1 }));
    expect(written).toEqual(["0x1"]);
  });

  it("still updates an edge whose bend changed", () => {
    const core = headless();
    const graph = viewOf("avl_tree");
    const [key] = bendKeys(graph.edges);
    reconcile(core, graph, () => ({ x: 1, y: 1 }), new Map([[key ?? "", 40]]));
    const edge = core.getElementById(graph.edges[0]?.id ?? "");
    expect(edge.data("bend")).toBe(40);
    reconcile(core, graph, () => ({ x: 1, y: 1 }));
    expect(edge.data("bend")).toBe(0);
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

  it("reports an animated layout done once its animations end", async () => {
    const core = headless();
    const graph = viewOf("doubly_list");
    reconcile(core, graph, () => ({ x: 0, y: 0 }));
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("lanes", nodes, edges, detectTopology(graph.nodes, graph.edges));
    const done = vi.fn();
    runLayout(core, { strategy: "lanes", positions, pinned: new Map(), animate: true, onDone: done });
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(done).toHaveBeenCalledTimes(1);
    expect(core.getElementById("0x405010").position()).toEqual(positions.get("0x405010"));
  });

  it("stops a superseded animated layout without reporting it done", async () => {
    const core = headless();
    const graph = viewOf("doubly_list");
    reconcile(core, graph, () => ({ x: 0, y: 0 }));
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("lanes", nodes, edges, detectTopology(graph.nodes, graph.edges));
    const stale = vi.fn();
    const first = runLayout(core, { strategy: "lanes", positions, pinned: new Map(), animate: true, onDone: stale });
    first.stop();
    const fresh = vi.fn();
    runLayout(core, { strategy: "lanes", positions, pinned: new Map(), animate: false, onDone: fresh });
    await new Promise((resolve) => setTimeout(resolve, 400));
    expect(stale).not.toHaveBeenCalled();
    expect(fresh).toHaveBeenCalledTimes(1);
    expect(core.getElementById("0x405010").position()).toEqual(positions.get("0x405010"));
  });

  it("reports an organic layout done once, and a stopped one never", () => {
    const core = headless();
    const graph = viewOf("doubly_list");
    reconcile(core, graph, () => ({ x: 0, y: 0 }));
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("lanes", nodes, edges, detectTopology(graph.nodes, graph.edges));
    const done = vi.fn();
    const handle = runLayout(core, { strategy: "organic", positions, pinned: new Map(), animate: false, onDone: done });
    handle.stop();
    expect(done).toHaveBeenCalledTimes(1);
  });

  it("never zooms in past the readable maximum when fitting", () => {
    const core = headless();
    reconcile(core, physical([heapNode("0x1")], []), () => ({ x: 0, y: 0 }));
    vi.spyOn(core, "width").mockReturnValue(800);
    vi.spyOn(core, "height").mockReturnValue(600);
    expect(fitCamera(core)).toBe(true);
    expect(core.zoom()).toBe(MAX_FIT_ZOOM);
    expect(badgeAnchors(core).has("0x1")).toBe(true);
  });

  it("waits for a canvas with a size before framing", () => {
    const core = headless();
    reconcile(core, physical([heapNode("0x1")], []), () => ({ x: 0, y: 0 }));
    // A canvas inside a hidden or not yet laid out panel has no size.
    vi.spyOn(core, "width").mockReturnValue(0);
    vi.spyOn(core, "height").mockReturnValue(0);
    const before = core.zoom();
    expect(fitCamera(core)).toBe(false);
    expect(core.zoom()).toBe(before);
  });

  it("keeps every node of a large tree inside the free canvas area", () => {
    const core = headless();
    const graph = viewOf("avl_tree");
    const { nodes, edges } = layoutInput(graph);
    const positions = computePositions("tree", nodes, edges, detectTopology(graph.nodes, graph.edges));
    // Spread the tree far wider and taller than the canvas.
    reconcile(core, graph, (id) => {
      const p = positions.get(id) ?? { x: 0, y: 0 };
      return { x: p.x * 6, y: p.y * 6 };
    });
    vi.spyOn(core, "width").mockReturnValue(640);
    vi.spyOn(core, "height").mockReturnValue(420);
    const insets = { top: 90, right: 0, bottom: 0, left: 0 };
    expect(fitCamera(core, insets)).toBe(true);
    expect(core.zoom()).toBeLessThan(0.35);
    core.nodes().forEach((node) => {
      const box = node.renderedBoundingBox({ includeOverlays: false });
      expect(box.x1).toBeGreaterThanOrEqual(FIT_PADDING - 1);
      expect(box.x2).toBeLessThanOrEqual(640 - FIT_PADDING + 1);
      expect(box.y1).toBeGreaterThanOrEqual(insets.top + FIT_PADDING - 1);
      expect(box.y2).toBeLessThanOrEqual(420 - FIT_PADDING + 1);
    });
  });

  it("zooms around the canvas centre within the user zoom range", () => {
    const core = headless();
    reconcile(core, physical([heapNode("0x1")], []), () => ({ x: 0, y: 0 }));
    vi.spyOn(core, "width").mockReturnValue(800);
    vi.spyOn(core, "height").mockReturnValue(600);
    zoomBy(core, 2);
    expect(core.zoom()).toBe(2);
    for (let i = 0; i < 10; i++) zoomBy(core, 2);
    expect(core.zoom()).toBe(MAX_ZOOM);
    for (let i = 0; i < 60; i++) zoomBy(core, 0.5);
    expect(core.zoom()).toBe(MIN_ZOOM);
  });
});

describe("badgeAnchors", () => {
  type Box = BoundingBox12 & BoundingBoxWH;
  type BoxFn = (this: Collection, options?: BoundingBoxOptions) => Box;

  /** DSU roots at y = 100 (node tops at 64), one `parent` self-loop each, plus a plain node. */
  function rootsWithLoops(): Core {
    const core = cytoscape({ headless: true, styleEnabled: true, style: GRAPH_STYLESHEET });
    cy = core;
    reconcile(core, viewOf("dsu_roots_initialised", "logical"), (id) => ({ x: Number(id.replace("vertex-", "")) * 200, y: 100 }));
    core.add({ group: "nodes", data: { id: "plain", width: 72, height: 72 }, position: { x: -400, y: 100 } });
    return core;
  }

  /**
   * Headless Cytoscape has no renderer to route edges, so a loop's box collapses onto its
   * node's centre. Stub the box the canvas renderer reports for a loop drawn above its node.
   */
  function stubLoopBox(top: number): void {
    const proto = Object.getPrototypeOf(cy!.collection()) as { renderedBoundingBox: BoxFn };
    const original = proto.renderedBoundingBox;
    vi.spyOn(proto, "renderedBoundingBox").mockImplementation(function (this: Collection, options?: BoundingBoxOptions): Box {
      const box = original.call(this, options);
      const loops = this.nonempty() && this.edges("[?loop]").length === this.length;
      return loops ? { ...box, y1: top, h: box.y2 - top } : box;
    });
  }

  it("anchors a node without a loop at the top of its card", () => {
    const core = rootsWithLoops();
    const plain = core.getElementById("plain");
    expect(badgeAnchors(core).get("plain")).toEqual({ x: plain.renderedPosition().x, y: plain.renderedBoundingBox({ includeLabels: false }).y1 });
  });

  it("lifts a root's badges above its self-loop and label", () => {
    const core = rootsWithLoops();
    expect(core.edges("[?loop]")).toHaveLength(6);
    stubLoopBox(10);
    const anchors = badgeAnchors(core);
    const root = core.getElementById("vertex-2");
    expect(root.renderedBoundingBox({ includeLabels: false }).y1).toBe(64);
    expect(anchors.get("vertex-2")).toEqual({ x: root.renderedPosition().x, y: 10 });
    expect(anchors.get("plain")?.y).toBe(core.getElementById("plain").renderedBoundingBox({ includeLabels: false }).y1);
  });

  it("never lowers an anchor below the card when the loop box lies inside it", () => {
    const core = rootsWithLoops();
    // Unstubbed: the headless loop box sits around the node centre (y = 100).
    expect(core.getElementById("vertex-0").connectedEdges("[?loop]").renderedBoundingBox({ includeLabels: true }).y1).toBeGreaterThan(64);
    expect(badgeAnchors(core).get("vertex-0")?.y).toBe(64);
  });
});

describe("fitViewport", () => {
  const size = { width: 800, height: 600 };

  it("centres a small graph in the free area at the readable maximum", () => {
    const { zoom, pan } = fitViewport({ x1: 0, y1: 0, w: 100, h: 50 }, size, { top: 100, right: 0, bottom: 0, left: 0 });
    expect(zoom).toBe(MAX_FIT_ZOOM);
    // The box centre lands on the centre of the area below the 100px inset.
    expect(pan.x + zoom * 50).toBeCloseTo(400);
    expect(pan.y + zoom * 25).toBeCloseTo(100 + (600 - 100) / 2);
  });

  it("zooms out as far as a large graph needs", () => {
    const { zoom, pan } = fitViewport({ x1: -2000, y1: -500, w: 4000, h: 1000 }, size);
    expect(zoom).toBeCloseTo((800 - 2 * FIT_PADDING) / 4000);
    expect(zoom * -2000 + pan.x).toBeCloseTo(FIT_PADDING);
  });

  it("never divides by an empty box", () => {
    const { zoom } = fitViewport({ x1: 5, y1: 5, w: 0, h: 0 }, size);
    expect(zoom).toBe(MAX_FIT_ZOOM);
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

  it("estimates the badge overlay width from its widest row", () => {
    const bare = badgeWidth({ pointers: [], release: null, dangling: false });
    const one = badgeWidth({ pointers: ["head"], release: null, dangling: false });
    const two = badgeWidth({ pointers: ["head", "tail"], release: null, dangling: false });
    expect(bare).toBe(0);
    expect(one).toBeGreaterThan(40);
    expect(two).toBeGreaterThan(2 * one);
    expect(badgeWidth({ pointers: [], release: "free", dangling: true })).toBeGreaterThan(badgeWidth({ pointers: [], release: "free", dangling: false }));
    expect(layoutInput(viewOf("avl_free_step")).nodes.every((n) => n.badgeWidth !== undefined)).toBe(true);
  });

  it("explains how a block was released", () => {
    const freed = viewOf("avl_free_step").nodes.find((n) => n.release)!;
    expect(statusText(freed)).toBe("Freed by free(node)");
    expect(statusText({ release: "tcache", retained: false, raw: freed.raw })).toContain("tcache");
    expect(statusText({ release: null, retained: true, raw: freed.raw })).toContain("grace");
    expect(statusText({ release: null, retained: false, raw: freed.raw })).toBe("");
  });
});
