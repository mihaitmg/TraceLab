// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from "node:fs";
import cytoscape from "cytoscape";
import { describe, expect, it, vi } from "vitest";
import type { ExecutionSnapshot } from "../../api/contracts";
import { parseRecording } from "../../api/recording";
import { snapshot } from "../../test/builders";
import { graphFrames, heapNode, link, topologyOf, viewOf } from "../../test/graphFixtures";
import { computeBends } from "./edgeBends";
import { buildViewGraph, layoutInput, type ViewGraph } from "./graphModel";
import { organicPositions, planLayout, type LayoutPlan } from "./layoutPlan";
import { chooseStrategy, computePositions, type LayoutMode, type LayoutNode } from "./layouts";
import { BADGE_RESERVE, COMPONENT_GAP, intersects, weakComponents, type Extent } from "./packing";

// Pass-through spy: counts the headless cores `organicPositions` creates.
vi.mock("cytoscape", async (importOriginal) => {
  const actual = await importOriginal<{ default: typeof cytoscape }>();
  return { default: vi.fn(actual.default) };
});

const MODES: readonly LayoutMode[] = ["auto", "hierarchical", "organic", "circular"];

function plan(graph: ViewGraph, mode: LayoutMode = "auto"): LayoutPlan {
  const topology = topologyOf(graph);
  return planLayout(graph, topology, chooseStrategy(graph.view, topology, mode), mode);
}

function physical(nodes: ReturnType<typeof heapNode>[], edges: ReturnType<typeof link>[], frame: Partial<ExecutionSnapshot> = {}): ViewGraph {
  return buildViewGraph({ frame: snapshot(1, { graph: { nodes, edges, logical_graph: null }, ...frame }), history: [], requested: "physical" });
}

function cardBox(n: LayoutNode, p: { x: number; y: number }): Extent {
  return { left: p.x - n.width / 2, top: p.y - n.height / 2, right: p.x + n.width / 2, bottom: p.y + n.height / 2 };
}

/** Every packed component is disjoint from the others, and holds the cards of its nodes. */
function expectPacked(graph: ViewGraph, result: LayoutPlan) {
  const { nodes } = layoutInput(graph);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const boxes = result.components.map((c) => c.extent);
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) expect(intersects(boxes[i]!, boxes[j]!), `components ${String(i)} and ${String(j)}`).toBe(false);
  for (const c of result.components) {
    for (const id of c.ids) {
      const card = cardBox(byId.get(id)!, result.positions.get(id)!);
      expect(card.left >= c.extent.left && card.right <= c.extent.right && card.top >= c.extent.top + BADGE_RESERVE && card.bottom <= c.extent.bottom, id).toBe(true);
    }
  }
}

const graphHeader = (id: string, slots: string[]) => heapNode(id, { type: "struct Graph", c_type: "struct Graph", pointers: ["g"], self_ref_order: [], fields: Object.fromEntries(slots.map((s, i) => [`adj[${String(i)}]`, s])) });
const edgeNode = (id: string, next = "NULL") => heapNode(id, { type: "struct Edge", c_type: "struct Edge", self_ref_order: ["next"], fields: { to: 1, next } });
const queueHeader = (id: string) => heapNode(id, { type: "struct Queue", c_type: "struct Queue", pointers: ["q"], self_ref_order: [], fields: { head: "0x1", tail: "0x2" } });
const qNode = (id: string, next = "NULL") => heapNode(id, { type: "struct QNode", c_type: "struct QNode", self_ref_order: ["next"], fields: { v: 0, next } });

/** A graph header with two adjacency chains, and a BFS queue of two nodes. */
function graphAndQueue(extra: ReturnType<typeof heapNode>[] = []): ViewGraph {
  return physical(
    [graphHeader("0x4010", ["0x4080", "0x40c0"]), edgeNode("0x4080", "0x4060"), edgeNode("0x4060"), edgeNode("0x40c0"), queueHeader("0x7ffe970"), qNode("0x4440", "0x4120"), qNode("0x4120"), ...extra],
    [
      link("0x4010", "0x4080", "adj[0]"),
      link("0x4010", "0x40c0", "adj[1]"),
      link("0x4080", "0x4060", "next"),
      link("0x7ffe970", "0x4440", "head"),
      link("0x7ffe970", "0x4120", "tail"),
      link("0x4440", "0x4120", "next"),
    ],
  );
}

describe("planLayout: one structure", () => {
  it("keeps the global layout unchanged for every single-component fixture and mode", () => {
    let checked = 0;
    for (const name of Object.keys(graphFrames)) {
      for (const view of ["physical", "logical"] as const) {
        const graph = viewOf(name, view);
        const { nodes, edges } = layoutInput(graph);
        const components = weakComponents(nodes, edges);
        if (graph.view !== view || components.length > 1) continue;
        const topology = topologyOf(graph);
        for (const mode of MODES) {
          const strategy = chooseStrategy(graph.view, topology, mode);
          const positions = computePositions(strategy, nodes, edges, topology);
          const result = planLayout(graph, topology, strategy, mode);
          expect(result.packed, name).toBe(false);
          expect(result.positions, `${name} ${mode}`).toEqual(positions);
          expect(result.bends).toEqual(computeBends(strategy, nodes, edges, topology, positions));
          checked++;
        }
      }
    }
    expect(checked).toBeGreaterThanOrEqual(30);
  });
});

describe("planLayout: independent structures", () => {
  it("lays out each structure on its own and stacks them without overlap", () => {
    const graph = graphAndQueue();
    const result = plan(graph);
    expect(result.packed).toBe(true);
    expect(result.components.map((c) => [c.ids[0], c.strategy])).toEqual([
      ["0x4010", "lanes"],
      ["0x7ffe970", "lanes"],
    ]);
    expectPacked(graph, result);
    const [g, q] = result.components;
    expect(g!.extent.left).toBe(0);
    expect(q!.extent.left).toBe(0);
    expect(q!.extent.top - g!.extent.bottom).toBeGreaterThanOrEqual(COMPONENT_GAP - 1);
  });

  it("packs every manual override, organic components included", () => {
    const graph = graphAndQueue();
    for (const mode of MODES) {
      const result = plan(graph, mode);
      expect(result.packed, mode).toBe(true);
      expect(new Set(result.components.map((c) => c.strategy)).size, mode).toBe(1);
      expectPacked(graph, result);
    }
  });

  it("keeps a structure where it is while the other one changes", () => {
    const before = plan(graphAndQueue());
    const after = plan(graphAndQueue([qNode("0x4500")]));
    for (const id of ["0x4010", "0x4080", "0x4060", "0x40c0"]) expect(after.positions.get(id), id).toEqual(before.positions.get(id));
  });

  it("puts freed and leaked cards in a row below the structures", () => {
    const freed = heapNode("0x4900", { is_freed: true, status: "freed", freed_via: "free", pointers: ["tmp"] });
    const leaked = heapNode("0x4300", { status: "leaked" });
    const graph = graphAndQueue([freed, leaked]);
    const result = plan(graph);
    expectPacked(graph, result);
    const [, q, first, second] = result.components;
    expect([first!.ids, second!.ids]).toEqual([["0x4300"], ["0x4900"]]);
    expect(first!.extent.top).toBe(second!.extent.top);
    expect(first!.extent.top).toBeGreaterThan(q!.extent.bottom);
    // The freed card's badges (`[FREED]`, `tmp ↓`) belong to its own box.
    const card = layoutInput(graph).nodes.find((n) => n.id === "0x4900")!;
    expect(second!.extent.right - second!.extent.left).toBeGreaterThanOrEqual(Math.max(card.width, card.badgeWidth ?? 0));
  });

  it("flows lone roots in rows that clear their self-loops and badges", () => {
    for (const view of ["physical", "logical"] as const) {
      const graph = viewOf("dsu_roots_initialised", view);
      const result = plan(graph);
      expect(result.packed, view).toBe(true);
      expect(result.components.every((c) => c.ids.length === 1)).toBe(true);
      expect(new Set(result.components.map((c) => c.extent.top)).size, view).toBeGreaterThan(1);
      expectPacked(graph, result);
    }
  });

  it("draws a parent-pointer forest side by side, like the global tree layout", () => {
    const graph = viewOf("dsu_node_table");
    const result = plan(graph);
    expect(result.packed).toBe(true);
    expect(result.components.every((c) => c.strategy === "tree")).toBe(true);
    expect(new Set(result.components.map((c) => c.extent.top))).toEqual(new Set([0]));
    expectPacked(graph, result);
  });
});

describe("planLayout: showcase BFS", () => {
  const frames = parseRecording(readFileSync(new URL("../../../public/recordings/showcase-demo.tracelab.json", import.meta.url), "utf8")).frames;
  const live = frames
    .map((frame, index) => ({ index, graph: buildViewGraph({ frame, history: [], requested: "physical" }) }))
    .filter(({ graph }) => ["struct Graph", "struct Queue"].every((type) => graph.nodes.some((n) => n.typeName === type)));

  it("records the graph and the queue live together", () => {
    expect(live.length).toBeGreaterThan(50);
    expect(live.some(({ index }) => index === 173)).toBe(true);
  });

  it("separates the graph from the queue on every BFS stop, the graph first", () => {
    let filled = 0;
    for (const { index, graph } of live) {
      const result = plan(graph);
      expect(result.packed, String(index)).toBe(true);
      expectPacked(graph, result);
      const owner = (type: string) => result.components.findIndex((c) => c.ids.some((id) => graph.nodes.find((n) => n.id === id)?.typeName === type));
      expect(owner("struct Graph"), String(index)).toBe(0);
      // An empty queue is a lone card in the row below; a filled one comes right after the graph.
      const queue = result.components[owner("struct Queue")]!;
      if (queue.ids.length > 1) {
        filled++;
        expect(owner("struct Queue"), String(index)).toBe(1);
      } else {
        expect(queue.extent.top, String(index)).toBeGreaterThan(result.components[0]!.extent.bottom);
      }
    }
    expect(filled).toBeGreaterThan(50);
  });

  it("never moves the graph while only the queue changes", () => {
    const graphPart = (graph: ViewGraph) => {
      const ids = new Set(weakComponents(graph.nodes, graph.edges).find((c) => c.some((id) => graph.nodes.find((n) => n.id === id)?.typeName === "struct Graph")));
      return { ids, key: graph.edges.filter((e) => ids.has(e.source)).map((e) => `${e.source}>${e.target}`).sort().join(",") };
    };
    let compared = 0;
    for (let i = 1; i < live.length; i++) {
      const a = live[i - 1]!;
      const b = live[i]!;
      const partA = graphPart(a.graph);
      const partB = graphPart(b.graph);
      if (partA.key !== partB.key) continue;
      const pa = plan(a.graph).positions;
      const pb = plan(b.graph).positions;
      for (const id of partA.ids) expect(pb.get(id), `${String(b.index)} ${id}`).toEqual(pa.get(id));
      compared++;
    }
    expect(compared).toBeGreaterThan(20);
  });
});

describe("organicPositions cache", () => {
  const ring = (prefix: string, width = 120): LayoutNode[] => ["a", "b", "c", "d"].map((id) => ({ id: `${prefix}${id}`, width, height: 80, pointers: [] }));
  const ringEdges = (prefix: string) => ["a>b", "b>c", "c>d", "d>a", "a>c"].map((pair, slot) => {
    const [source = "", target = ""] = pair.split(">");
    return { source: `${prefix}${source}`, target: `${prefix}${target}`, label: "next", slot };
  });
  const seed = (nodes: LayoutNode[]) => new Map(nodes.map((n, i) => [n.id, { x: i * 200, y: (i % 2) * 150 }]));
  const cores = () => vi.mocked(cytoscape).mock.calls.length;

  it("settles an unchanged component once and reuses its positions", () => {
    const nodes = ring("cache-hit-");
    const before = cores();
    const first = organicPositions(nodes, ringEdges("cache-hit-"), seed(nodes));
    expect(cores()).toBe(before + 1);
    const second = organicPositions(nodes, ringEdges("cache-hit-"), seed(nodes));
    expect(cores()).toBe(before + 1);
    expect(second).toEqual(first);
    // Callers get their own copy: editing one never corrupts the cache.
    second.get("cache-hit-a")!.x += 999;
    expect(organicPositions(nodes, ringEdges("cache-hit-"), seed(nodes))).toEqual(first);
  });

  it("matches a fresh computation on a hit", () => {
    const nodes = ring("cache-fresh-");
    const cached = organicPositions(nodes, ringEdges("cache-fresh-"), seed(nodes));
    const renamed = ring("cache-fresh2-");
    const fresh = organicPositions(renamed, ringEdges("cache-fresh2-"), seed(renamed));
    expect([...fresh.values()]).toEqual([...cached.values()]);
  });

  it("settles again when a card size, a link or the seed changes", () => {
    const nodes = ring("cache-miss-");
    organicPositions(nodes, ringEdges("cache-miss-"), seed(nodes));
    const before = cores();
    const wider = ring("cache-miss-", 180);
    organicPositions(wider, ringEdges("cache-miss-"), seed(wider));
    organicPositions(nodes, ringEdges("cache-miss-").slice(0, 4), seed(nodes));
    organicPositions(nodes, ringEdges("cache-miss-"), new Map([...seed(nodes)].map(([id, p]) => [id, { x: p.x + 1, y: p.y }])));
    expect(cores()).toBe(before + 3);
  });

  it("stays bounded, dropping the least recently used component first", () => {
    const first = ring("cache-lru-0-");
    organicPositions(first, ringEdges("cache-lru-0-"), seed(first));
    for (let i = 1; i <= 64; i++) {
      const nodes = ring(`cache-lru-${String(i)}-`);
      organicPositions(nodes, ringEdges(`cache-lru-${String(i)}-`), seed(nodes));
    }
    const before = cores();
    organicPositions(first, ringEdges("cache-lru-0-"), seed(first));
    expect(cores()).toBe(before + 1);
  });
});
