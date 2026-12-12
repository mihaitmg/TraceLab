import { describe, expect, it } from "vitest";
import { bendKeys } from "./edgeBends";
import type { LayoutEdge, LayoutNode, Positions } from "./layouts";
import {
  BADGE_RESERVE,
  COMPONENT_GAP,
  LOOP_RESERVE,
  compareIds,
  componentAnchor,
  componentExtent,
  intersects,
  orderComponents,
  packOffsets,
  translate,
  weakComponents,
  type Extent,
  type PackItem,
} from "./packing";

const node = (id: string, width = 100, height = 60, extra: Partial<LayoutNode> = {}): LayoutNode => ({ id, width, height, pointers: [], ...extra });
const edge = (source: string, target: string, label = "next"): LayoutEdge => ({ source, target, label, slot: 0 });
const item = (width: number, height: number, singleton = false, left = 0, top = 0): PackItem => ({ extent: { left, top, right: left + width, bottom: top + height }, singleton });

function placed(items: readonly PackItem[], offsets: readonly { x: number; y: number }[]): Extent[] {
  return items.map((it, i) => translate(it.extent, offsets[i] ?? { x: 0, y: 0 }));
}

function expectDisjoint(boxes: readonly Extent[]) {
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) expect(intersects(boxes[i]!, boxes[j]!), `boxes ${String(i)} and ${String(j)}`).toBe(false);
}

describe("weakComponents", () => {
  it("keeps a connected structure in one component, whatever the edge direction", () => {
    const nodes = ["a", "b", "c", "d"].map((id) => node(id));
    expect(weakComponents(nodes, [edge("a", "b"), edge("c", "b"), edge("d", "c")])).toEqual([["a", "b", "c", "d"]]);
  });

  it("splits independent structures and isolated cards, members in input order", () => {
    const nodes = ["g", "q", "e1", "n1", "e2", "n2", "freed"].map((id) => node(id));
    const edges = [edge("g", "e1", "adj[0]"), edge("g", "e2", "adj[1]"), edge("q", "n1", "head"), edge("q", "n2", "tail"), edge("n1", "n2")];
    expect(weakComponents(nodes, edges)).toEqual([["g", "e1", "e2"], ["q", "n1", "n2"], ["freed"]]);
  });

  it("ignores self-loops and edges to undrawn nodes", () => {
    const nodes = [node("root"), node("other")];
    expect(weakComponents(nodes, [edge("root", "root", "parent"), edge("other", "ghost")])).toEqual([["root"], ["other"]]);
  });
});

describe("component order", () => {
  it("compares addresses numerically, not as text", () => {
    expect(compareIds("0x406010", "0x7fffffffe970")).toBeLessThan(0);
    expect(compareIds("0x9", "0x10")).toBeLessThan(0);
    expect(compareIds("0xffffffffffffff00", "0xfffffffffffffff0")).toBeLessThan(0);
    expect(compareIds("0x10", "v2")).toBeLessThan(0);
    expect(compareIds("v2", "v10")).toBeLessThan(0);
  });

  it("anchors a component at its lowest-addressed root, or its lowest address in a ring", () => {
    expect(componentAnchor(["0x30", "0x10", "0x20"], [edge("0x30", "0x10"), edge("0x10", "0x20")])).toBe("0x30");
    expect(componentAnchor(["0x30", "0x10", "0x20"], [edge("0x30", "0x10"), edge("0x10", "0x20"), edge("0x20", "0x30")])).toBe("0x10");
  });

  it("puts structures before singletons and keeps their order while nodes come and go", () => {
    // A heap graph header at a low address, a stack queue header high up: as the queue
    // gains and loses nodes (some at addresses below the graph's), it stays second.
    const graphEdges = [edge("0x406010", "0x406080", "adj[0]"), edge("0x406080", "0x406060")];
    const steps = [
      [edge("0x7ffe970", "0x406440", "head"), edge("0x7ffe970", "0x406440", "tail")],
      [edge("0x7ffe970", "0x406440", "head"), edge("0x7ffe970", "0x400020", "tail"), edge("0x406440", "0x400020")],
      [edge("0x7ffe970", "0x400020", "head"), edge("0x7ffe970", "0x400020", "tail")],
    ];
    for (const queueEdges of steps) {
      const edges = [...graphEdges, ...queueEdges];
      const ids = [...new Set(edges.flatMap((e) => [e.source, e.target])), "0x400000"];
      const ordered = orderComponents(weakComponents(ids.map((id) => node(id)), edges), edges);
      expect(ordered.map((c) => componentAnchor(c, edges))).toEqual(["0x406010", "0x7ffe970", "0x400000"]);
    }
  });
});

describe("componentExtent", () => {
  const positions: Positions = new Map([
    ["a", { x: 0, y: 0 }],
    ["b", { x: 300, y: 0 }],
  ]);

  it("covers the cards and reserves room for their badges above", () => {
    expect(componentExtent([node("a"), node("b")], [edge("a", "b")], positions, new Map())).toEqual({ left: -50, top: -30 - BADGE_RESERVE, right: 350, bottom: 30 });
  });

  it("widens for a badge row wider than its card and rises over a self-loop", () => {
    const extent = componentExtent([node("a", 100, 60, { badgeWidth: 260 }), node("b")], [edge("a", "b"), edge("a", "a", "parent")], positions, new Map());
    expect(extent.left).toBe(-130);
    expect(extent.top).toBe(-30 - LOOP_RESERVE - BADGE_RESERVE);
  });

  it("includes the apex of a bent skip edge", () => {
    const edges = [edge("a", "b")];
    const bent = componentExtent([node("a"), node("b")], edges, positions, new Map([[bendKeys(edges)[0]!, 400]]));
    // Normal (-uy, ux) of a left-to-right edge points down: the arc peaks 200 px below.
    expect(bent.bottom).toBeGreaterThanOrEqual(200);
    expect(bent.top).toBe(-30 - BADGE_RESERVE);
  });
});

describe("packOffsets", () => {
  it("stacks structures left-aligned at x = 0 and wraps singletons in rows below", () => {
    const items = [item(600, 300, false, 120, 40), item(400, 200, false, -50, -10), ...Array.from({ length: 9 }, () => item(100, 80, true, 7, 9))];
    const boxes = placed(items, packOffsets(items, "column"));
    expectDisjoint(boxes);
    expect(boxes[0]).toEqual({ left: 0, top: 0, right: 600, bottom: 300 });
    expect(boxes[1]).toEqual({ left: 0, top: 300 + COMPONENT_GAP, right: 400, bottom: 500 + COMPONENT_GAP });
    const singletons = boxes.slice(2);
    expect(Math.min(...singletons.map((b) => b.top))).toBe(500 + 2 * COMPONENT_GAP);
    expect(Math.max(...singletons.map((b) => b.right))).toBeLessThanOrEqual(600);
    expect(new Set(singletons.map((b) => b.top)).size).toBeGreaterThan(1);
  });

  it("puts trees side by side top-aligned with singletons in a grid on their right", () => {
    const items = [item(300, 400), item(200, 150), item(100, 80, true), item(100, 80, true), item(100, 80, true)];
    const boxes = placed(items, packOffsets(items, "row"));
    expectDisjoint(boxes);
    expect(boxes.slice(0, 2).map((b) => [b.left, b.top])).toEqual([
      [0, 0],
      [300 + COMPONENT_GAP, 0],
    ]);
    expect(Math.min(...boxes.slice(2).map((b) => b.left))).toBe(500 + 2 * COMPONENT_GAP);
  });
});
