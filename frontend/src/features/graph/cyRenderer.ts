/**
 * Cytoscape adapter: differential reconciliation of a `ViewGraph` into a live `Core`,
 * layout application, and camera clamping. Existing elements are updated in place
 * inside one `cy.batch`, so stepping never wipes the canvas or moves untouched nodes.
 */
import type { Core, LayoutOptions, NodeSingular } from "cytoscape";
import type { ViewEdge, ViewGraph, ViewNode } from "./graphModel";
import { separate, type Point, type Positions, type Strategy } from "./layouts";

export const MIN_ZOOM = 0.35;
export const MAX_FIT_ZOOM = 1.15;
export const FIT_PADDING = 50;
const ANIMATION_MS = 220;

export interface NodeData {
  id: string;
  width: number;
  height: number;
  image: string;
  vertex: boolean;
  released: boolean;
  retained: boolean;
}

export interface EdgeData {
  id: string;
  source: string;
  target: string;
  label: string;
  labelX: number;
  labelY: number;
  logical: boolean;
  active: boolean;
  metric: boolean;
  intoReleased: boolean;
  fromReleased: boolean;
  retained: boolean;
}

export function nodeData(node: ViewNode): NodeData {
  return {
    id: node.id,
    width: node.image.width,
    height: node.image.height,
    image: node.image.uri,
    vertex: node.kind === "vertex",
    released: node.release !== null,
    retained: node.retained,
  };
}

export function edgeData(edge: ViewEdge, logical: boolean): EdgeData {
  return {
    id: edge.id,
    source: edge.source,
    target: edge.target,
    label: edge.label,
    labelX: edge.labelOffset.x,
    labelY: edge.labelOffset.y,
    logical,
    active: edge.active,
    metric: edge.active && edge.metricLabel !== null,
    intoReleased: edge.intoReleased,
    fromReleased: edge.fromReleased,
    retained: edge.retained,
  };
}

export interface ReconcileResult {
  added: string[];
  removed: string[];
}

/**
 * Bring the canvas in line with `graph`: drop vanished elements, update the data of
 * surviving ones without touching their positions, and add new nodes at `place(id)`.
 */
export function reconcile(cy: Core, graph: ViewGraph, place: (id: string) => Point | undefined): ReconcileResult {
  const nodeIds = new Set(graph.nodes.map((n) => n.id));
  const edgeIds = new Set(graph.edges.map((e) => e.id));
  const added: string[] = [];
  const removed: string[] = [];
  const logical = graph.view === "logical";
  cy.batch(() => {
    cy.edges().forEach((edge) => {
      if (!edgeIds.has(edge.id())) edge.remove();
    });
    cy.nodes().forEach((node) => {
      if (!nodeIds.has(node.id())) {
        removed.push(node.id());
        node.remove();
      }
    });
    graph.nodes.forEach((node, i) => {
      const data = nodeData(node);
      const existing = cy.getElementById(node.id);
      if (existing.nonempty()) {
        existing.data(data);
        return;
      }
      added.push(node.id);
      cy.add({ group: "nodes", data, position: place(node.id) ?? { x: 160 + (i % 4) * 280, y: 120 + Math.floor(i / 4) * 180 } });
    });
    for (const edge of graph.edges) {
      const data = edgeData(edge, logical);
      const existing = cy.getElementById(edge.id);
      if (existing.nonempty()) existing.data(data);
      else cy.add({ group: "edges", data });
    }
  });
  return { added, removed };
}

/** Fit everything, but never zoom past a readable range. */
export function fitCamera(cy: Core): void {
  if (cy.nodes().empty()) return;
  cy.fit(undefined, FIT_PADDING);
  const zoom = cy.zoom();
  if (zoom > MAX_FIT_ZOOM || zoom < MIN_ZOOM) {
    cy.zoom(Math.min(MAX_FIT_ZOOM, Math.max(MIN_ZOOM, zoom)));
    cy.center();
  }
}

function sizesOf(cy: Core): Map<string, { width: number; height: number }> {
  return new Map(cy.nodes().map((n) => [n.id(), { width: Number(n.data("width")) || n.width(), height: Number(n.data("height")) || n.height() }]));
}

function currentPositions(cy: Core): Positions {
  return new Map(cy.nodes().map((n) => [n.id(), { ...n.position() }]));
}

export interface LayoutRun {
  strategy: Strategy;
  /** Deterministic targets (or the `cose` seed for the organic strategy). */
  positions: Positions;
  /** Nodes the user dragged: they stay where they were dropped. */
  pinned: ReadonlyMap<string, Point>;
  animate: boolean;
  onDone?: () => void;
}

export function runLayout(cy: Core, run: LayoutRun): void {
  if (cy.nodes().empty()) return;
  const target = (node: NodeSingular): Point => run.pinned.get(node.id()) ?? run.positions.get(node.id()) ?? node.position();
  const finish = () => {
    fitCamera(cy);
    run.onDone?.();
  };

  if (run.strategy !== "organic") {
    const layout = cy.layout({
      name: "preset",
      positions: target,
      fit: false,
      animate: run.animate,
      animationDuration: run.animate ? ANIMATION_MS : 0,
    } as LayoutOptions);
    layout.one("layoutstop", finish);
    layout.run();
    return;
  }

  cy.batch(() => {
    cy.nodes().forEach((node) => {
      node.position(target(node));
    });
  });
  const cose = cy.layout({
    name: "cose",
    animate: false,
    randomize: false,
    fit: false,
    nodeRepulsion: () => 1_000_000,
    idealEdgeLength: () => 160,
    edgeElasticity: () => 0.45,
    gravity: 0.2,
    componentSpacing: 100,
    numIter: 1000,
    nodeDimensionsIncludeLabels: true,
    padding: FIT_PADDING,
  });
  cose.one("layoutstop", () => {
    // Radial anti-overlap guard: cose alone can still crush cards together.
    const guarded = separate(currentPositions(cy), sizesOf(cy));
    cy.batch(() => {
      cy.nodes().forEach((node) => {
        node.position(run.pinned.get(node.id()) ?? guarded.get(node.id()) ?? node.position());
      });
    });
    finish();
  });
  cose.run();
}

/** Screen anchor (top centre) of every node, for the HTML pointer-badge overlay. */
export function badgeAnchors(cy: Core): Map<string, Point> {
  const anchors = new Map<string, Point>();
  cy.nodes().forEach((node) => {
    const box = node.renderedBoundingBox({ includeLabels: false });
    anchors.set(node.id(), { x: node.renderedPosition().x, y: box.y1 });
  });
  return anchors;
}
