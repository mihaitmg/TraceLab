/**
 * Cytoscape adapter: differential reconciliation of a `ViewGraph` into a live `Core`,
 * layout application, and camera framing. Existing elements are updated in place
 * inside one `cy.batch`, so stepping never wipes the canvas or moves untouched nodes.
 */
import type { Core, LayoutOptions, NodeSingular, SingularElementReturnValue } from "cytoscape";
import { bendKeys, NO_BENDS, type Bends } from "./edgeBends";
import type { ViewEdge, ViewGraph, ViewNode } from "./graphModel";
import { separate, type Point, type Positions, type Strategy } from "./layouts";

/** Zoom range for user wheel/pinch and the toolbar buttons. */
export const MIN_ZOOM = 0.02;
export const MAX_ZOOM = 3;
/** Fitting a small graph never zooms in past this (one card would fill the canvas). */
export const MAX_FIT_ZOOM = 1.15;
export const FIT_PADDING = 48;
/** Factor of one toolbar zoom step. */
export const ZOOM_STEP = 1.25;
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
  loop: boolean;
  /** Control-point distance of a bent skip edge; 0 draws the edge straight. */
  bend: number;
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

export function edgeData(edge: ViewEdge, logical: boolean, bend = 0): EdgeData {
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
    loop: edge.loop,
    bend,
  };
}

/**
 * Merge `data` into a surviving element only when a value differs: Cytoscape restyles the
 * element and fires `data` on every write, even of identical values.
 */
function updateData(element: SingularElementReturnValue, data: NodeData | EdgeData): void {
  const current = element.data() as Record<string, unknown>;
  if (Object.entries(data).some(([key, value]) => current[key] !== value)) element.data(data);
}

export interface ReconcileResult {
  added: string[];
  removed: string[];
}

/**
 * Bring the canvas in line with `graph`: drop vanished elements, update the changed data
 * of surviving ones without touching their positions, add new nodes at `place(id)`, and
 * bend every edge as the current layout routes it (`bends`, keyed by `bendKeys`).
 */
export function reconcile(cy: Core, graph: ViewGraph, place: (id: string) => Point | undefined, bends: Bends = NO_BENDS): ReconcileResult {
  const nodeIds = new Set(graph.nodes.map((n) => n.id));
  const edgeIds = new Set(graph.edges.map((e) => e.id));
  const added: string[] = [];
  const removed: string[] = [];
  const logical = graph.view === "logical";
  const keys = bendKeys(graph.edges);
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
        updateData(existing, data);
        return;
      }
      added.push(node.id);
      cy.add({ group: "nodes", data, position: place(node.id) ?? { x: 160 + (i % 4) * 280, y: 120 + Math.floor(i / 4) * 180 } });
    });
    graph.edges.forEach((edge, i) => {
      const data = edgeData(edge, logical, bends.get(keys[i] ?? "") ?? 0);
      const existing = cy.getElementById(edge.id);
      if (existing.nonempty()) updateData(existing, data);
      else cy.add({ group: "edges", data });
    });
  });
  return { added, removed };
}

/** Screen space hidden behind overlays (toolbar, pointer badges), in rendered pixels. */
export interface Insets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export const NO_INSETS: Insets = { top: 0, right: 0, bottom: 0, left: 0 };

export interface Box {
  x1: number;
  y1: number;
  w: number;
  h: number;
}

export interface Viewport {
  zoom: number;
  pan: Point;
}

/**
 * Camera that shows all of `box` inside the part of a `width` × `height` canvas left
 * free by `insets`, with `padding` on every side. The zoom is capped at
 * `MAX_FIT_ZOOM` only: a large graph is zoomed out as far as it takes to fit, so no
 * node is ever left outside the visible canvas.
 */
export function fitViewport(box: Box, size: { width: number; height: number }, insets: Insets = NO_INSETS, padding = FIT_PADDING): Viewport {
  const availableWidth = Math.max(1, size.width - insets.left - insets.right - 2 * padding);
  const availableHeight = Math.max(1, size.height - insets.top - insets.bottom - 2 * padding);
  const fit = Math.min(availableWidth / Math.max(1, box.w), availableHeight / Math.max(1, box.h));
  const zoom = Math.min(MAX_FIT_ZOOM, Math.max(MIN_ZOOM, fit));
  const centerX = insets.left + padding + availableWidth / 2;
  const centerY = insets.top + padding + availableHeight / 2;
  return { zoom, pan: { x: centerX - zoom * (box.x1 + box.w / 2), y: centerY - zoom * (box.y1 + box.h / 2) } };
}

/**
 * Frame every node (and the edges and labels between them) inside the free part of
 * the canvas. Returns `false` when the canvas has no size yet (hidden or not laid
 * out), so the caller can retry once it is resized.
 */
export function fitCamera(cy: Core, insets: Insets = NO_INSETS): boolean {
  if (cy.nodes().empty()) return true;
  const width = cy.width();
  const height = cy.height();
  if (width <= 0 || height <= 0) return false;
  const box = cy.elements().boundingBox({ includeLabels: true, includeOverlays: false });
  cy.viewport(fitViewport(box, { width, height }, insets));
  return true;
}

/** Zoom by `factor` around the centre of the canvas, within the user zoom range. */
export function zoomBy(cy: Core, factor: number): void {
  const level = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, cy.zoom() * factor));
  cy.zoom({ level, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
}

function sizesOf(cy: Core): Map<string, { width: number; height: number }> {
  return new Map(cy.nodes().map((n) => [n.id(), { width: Number(n.data("width")) || n.width(), height: Number(n.data("height")) || n.height() }]));
}

function currentPositions(cy: Core): Positions {
  return new Map(cy.nodes().map((n) => [n.id(), { ...n.position() }]));
}

/** Force-directed pass of the organic strategy, seeded with the lane layout. */
export const COSE_OPTIONS: LayoutOptions = {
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
};

export interface LayoutRun {
  strategy: Strategy;
  /** Deterministic targets (or the `cose` seed for the organic strategy). */
  positions: Positions;
  /** Nodes the user dragged: they stay where they were dropped. */
  pinned: ReadonlyMap<string, Point>;
  animate: boolean;
  /** `positions` are final (components laid out and packed one by one): no `cose` pass. */
  packed?: boolean;
  /** Called once every node is in place (the caller frames the camera). */
  onDone?: () => void;
}

/** A started layout: `stop` halts its animations, and a stopped run never reports done. */
export interface LayoutHandle {
  stop: () => void;
}

const IDLE_LAYOUT: LayoutHandle = { stop: () => undefined };

export function runLayout(cy: Core, run: LayoutRun): LayoutHandle {
  if (cy.nodes().empty()) return IDLE_LAYOUT;
  const target = (node: NodeSingular): Point => run.pinned.get(node.id()) ?? run.positions.get(node.id()) ?? node.position();
  let live = true;
  const finish = () => {
    if (!live) return;
    live = false;
    run.onDone?.();
  };

  if (run.strategy !== "organic" || run.packed === true) {
    const layout = cy.layout({
      name: "preset",
      positions: target,
      fit: false,
      animate: run.animate,
      animationDuration: run.animate ? ANIMATION_MS : 0,
    } as LayoutOptions);
    layout.one("layoutstop", finish);
    layout.run();
    return {
      stop: () => {
        if (!live) return;
        // Cleared first: `stop()` emits `layoutstop`, which must not frame a superseded run.
        live = false;
        layout.stop();
      },
    };
  }

  cy.batch(() => {
    cy.nodes().forEach((node) => {
      node.position(target(node));
    });
  });
  // Synchronous (`animate: false`): done before this returns, so there is nothing to stop.
  const cose = cy.layout(COSE_OPTIONS);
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
  return IDLE_LAYOUT;
}

/**
 * Screen anchor (top centre) of every node, for the HTML pointer-badge overlay. A root's
 * self-loop is drawn above its node, so the badges sit above the loop and its label.
 */
export function badgeAnchors(cy: Core): Map<string, Point> {
  const anchors = new Map<string, Point>();
  cy.nodes().forEach((node) => {
    let top = node.renderedBoundingBox({ includeLabels: false }).y1;
    const loops = node.connectedEdges("[?loop]");
    if (loops.nonempty()) top = Math.min(top, loops.renderedBoundingBox({ includeLabels: true }).y1);
    anchors.set(node.id(), { x: node.renderedPosition().x, y: top });
  });
  return anchors;
}
