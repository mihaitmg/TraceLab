/**
 * Pure view model for the pointer and logical graph visualizer.
 *
 * The backend already projects the logical graph and infers variable roles
 * (`inspect/logical_graph.py`, `inspect/graph_semantics.py`); this module only selects a
 * view, drops edges that cannot be drawn, derives display state from runtime topology
 * (dangling = freed but still referenced), and smooths transient epilogue drops with a
 * short grace window computed from the recording itself.
 */
import type { ExecutionSnapshot, GraphEdge, GraphNode, LeakSite, LogicalGraphPayload } from "../../api/contracts";
import { classifyValue, hashName, shortAddress } from "../../lib/format";
import { fieldRows } from "./fieldRows";
import { badgeWidth } from "./graphText";
import { chooseStrategy, type LayoutEdge, type LayoutMode, type LayoutNode, type Strategy } from "./layouts";
import { detectTopology, type TopologyKind, type TopoNode } from "./topology";
import { memoryCardSvg, vertexSvg, type CardTone, type MemoryCard, type NodeImage, type VertexCard, type VertexTone } from "./nodeSvg";

export type ViewMode = "logical" | "physical";
export type NodeKind = "struct" | "vertex" | "index";
export type Release = "free" | "tcache" | null;

/** Frames a vanished, never-freed block stays visible (function epilogue `}` drops). */
export const GRACE_FRAMES = 2;

export interface ViewNode {
  id: string;
  kind: NodeKind;
  raw: GraphNode;
  typeName: string;
  pointers: readonly string[];
  selfRefs: readonly string[];
  /** Self-referential pointer fields that currently hold NULL. */
  nullSelfRefs: number;
  release: Release;
  dangling: boolean;
  retained: boolean;
  /** Proven unreachable while still allocated (a live leak). */
  leaked: boolean;
  /** Where and when it was lost, for a leaked block. */
  leak: LeakSite | null;
  image: NodeImage;
}

export interface ViewEdge {
  id: string;
  source: string;
  target: string;
  /** The real C field name (`next`, `adj[2]`) or `field: value` from the backend. */
  label: string;
  /** Child slot: position of the field among the source's self-referential fields. */
  slot: number;
  active: boolean;
  metricLabel: string | null;
  /** Live block → freed block: a dangling reference. */
  intoReleased: boolean;
  /** Edge stored inside an already freed block. */
  fromReleased: boolean;
  retained: boolean;
  /** A root pointing to itself (`n->parent = n`): drawn as a loop above the node. */
  loop: boolean;
  labelOffset: { x: number; y: number };
}

export interface ViewGraph {
  view: ViewMode;
  nodes: ViewNode[];
  edges: ViewEdge[];
  isForest: boolean;
}

interface RawGraph {
  nodes: readonly GraphNode[];
  edges: readonly GraphEdge[];
}

// ------------------------------------------------------------------ view selection
export function logicalPayload(frame: ExecutionSnapshot | null): LogicalGraphPayload | null {
  const payload = frame?.logical_graph ?? frame?.graph.logical_graph ?? null;
  return payload && payload.nodes.length > 0 ? payload : null;
}

/** The view actually shown: the requested one when available, logical first by default. */
export function resolveView(requested: ViewMode | null, frame: ExecutionSnapshot | null): ViewMode {
  const canProject = logicalPayload(frame) !== null;
  if (requested === "physical" || !canProject) return "physical";
  return "logical";
}

export function nodeKind(node: Pick<GraphNode, "type">): NodeKind {
  if (node.type === "LogicalVertex") return "vertex";
  if (node.type === "IndexNode") return "index";
  return "struct";
}

export function releaseOf(node: Pick<GraphNode, "is_freed" | "status" | "freed_via">): Release {
  if (!node.is_freed && node.status !== "freed") return null;
  return node.freed_via === "tcache" ? "tcache" : "free";
}

/** The loss site of a leaked block; `null` for any other node. */
export function leakOf(node: Pick<GraphNode, "status" | "leak">): LeakSite | null {
  return node.status === "leaked" ? node.leak : null;
}

export function isNullAddress(value: unknown): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === "string" && value.trim() === "") return true;
  return classifyValue(value) === "null";
}

/**
 * Edges whose endpoints both exist. Self-loops are kept: the backend only emits the
 * explicit self-reference of a root (`n->parent = n`, `parent[i] == i`) and drops every
 * other one, so a loop always means "this vertex is its own parent".
 */
export function drawableEdges(edges: readonly GraphEdge[], nodeIds: ReadonlySet<string>): GraphEdge[] {
  return edges.filter((e) => !isNullAddress(e.source) && !isNullAddress(e.target) && nodeIds.has(e.source) && nodeIds.has(e.target));
}

// ------------------------------------------------------------------ grace window
export interface Stabilized extends RawGraph {
  retainedNodes: ReadonlySet<string>;
  retainedEdges: ReadonlySet<string>;
}

function rawEdgeKey(e: Pick<GraphEdge, "source" | "target" | "label">): string {
  return `${e.source}->${e.target}:${e.label}`;
}

/**
 * Keep blocks that vanished within the last `GRACE_FRAMES` stops without being freed
 * (a function epilogue briefly drops the only local pointing at them). `history` is
 * the previous stops of the recording, nearest first. Retained blocks lose their
 * pointer badges; a block last seen freed is never retained (it was purged).
 */
export function withGrace(current: RawGraph, history: readonly RawGraph[]): Stabilized {
  const present = new Set(current.nodes.map((n) => n.id));
  const settled = new Set(present);
  const nodes = [...current.nodes];
  const retainedNodes = new Set<string>();
  for (const past of history.slice(0, GRACE_FRAMES)) {
    for (const node of past.nodes) {
      if (settled.has(node.id)) continue;
      settled.add(node.id);
      if (releaseOf(node) !== null) continue;
      retainedNodes.add(node.id);
      nodes.push({ ...node, pointers: [], is_active: false });
    }
  }

  const ids = new Set(nodes.map((n) => n.id));
  const edges = [...current.edges];
  const seen = new Set(edges.map(rawEdgeKey));
  const retainedEdges = new Set<string>();
  if (retainedNodes.size > 0) {
    for (const past of history.slice(0, GRACE_FRAMES)) {
      for (const edge of past.edges) {
        const key = rawEdgeKey(edge);
        if (seen.has(key) || !ids.has(edge.source) || !ids.has(edge.target)) continue;
        if (!retainedNodes.has(edge.source) && !retainedNodes.has(edge.target)) continue;
        seen.add(key);
        retainedEdges.add(key);
        edges.push(edge);
      }
    }
  }
  return { nodes, edges, retainedNodes, retainedEdges };
}

// ------------------------------------------------------------------ cards
const HEX = /^0x[0-9a-f]+$/i;

export function vertexMetric(node: Pick<GraphNode, "label">): string | null {
  return /\((.+)\)\s*$/.exec(node.label)?.[1] ?? null;
}

export function vertexCard(node: GraphNode, pointers: readonly string[]): VertexCard {
  const raw = node.fields.vertex;
  const index = typeof raw === "number" || typeof raw === "string" ? String(raw) : node.id.replace(/^\D+/, "");
  const metric = vertexMetric(node);
  const tone: VertexTone = pointers.length > 0 ? "pointed" : metric !== null && !metric.includes("∞") ? "finite" : "idle";
  return { index, metric, tone };
}

export function memoryCard(node: GraphNode, state: { release: Release; retained: boolean; dangling: boolean; pointers: readonly string[] }): MemoryCard {
  let tone: CardTone = "live";
  if (node.status === "leaked") tone = "leaked";
  else if (state.release) tone = state.release === "tcache" ? "tcache" : "freed";
  else if (state.retained) tone = "retained";
  else if (state.pointers.length > 0) tone = "pointed";
  const kind = nodeKind(node);
  return {
    title: HEX.test(node.id) ? shortAddress(node.id) : node.c_type || node.label,
    typeName: kind === "index" ? "index" : node.c_type || node.type,
    rows: fieldRows(node.fields),
    tone,
    dangling: state.dangling,
    indirect: leakOf(node)?.kind === "indirect",
  };
}

// ------------------------------------------------------------------ edges
const LABEL_SHIFT_X = [-24, -12, 0, 12, 24] as const;
const LABEL_SHIFT_Y = [-14, -9, -11, -16, -8] as const;

/**
 * Deterministic label stagger so labels on crossing chords do not stack at one point.
 * `ordinal` counts the edges between this source and target, so parallel edges differ
 * and adding an edge elsewhere moves no other label.
 */
export function labelOffset(source: string, target: string, ordinal: number): { x: number; y: number } {
  const slot = hashName(`${source}->${target}#${String(ordinal)}`) % LABEL_SHIFT_X.length;
  return { x: LABEL_SHIFT_X[slot] ?? 0, y: LABEL_SHIFT_Y[(slot + ordinal) % LABEL_SHIFT_Y.length] ?? -10 };
}

export function edgeSlot(edge: Pick<GraphEdge, "label" | "field_order_idx">, source: Pick<GraphNode, "self_ref_order"> | undefined): number {
  const index = source?.self_ref_order.indexOf(edge.label) ?? -1;
  return index >= 0 ? index : edge.field_order_idx;
}

/** Display label: the field name, plus the local bound to the active edge (`weight = 4`). */
export function edgeLabel(edge: Pick<GraphEdge, "label" | "active_metric_label">): string {
  const base = edge.label.trim();
  const metric = edge.active_metric_label?.trim();
  if (!metric) return base;
  return base ? `${base} (${metric})` : metric;
}

// ------------------------------------------------------------------ assembly
export function topoNode(raw: GraphNode): TopoNode {
  return {
    id: raw.id,
    kind: nodeKind(raw),
    typeName: raw.c_type || raw.type,
    pointers: raw.pointers,
    selfRefs: raw.self_ref_order,
    nullSelfRefs: raw.self_ref_order.filter((f) => isNullAddress(raw.fields[f])).length,
  };
}
export interface GraphInput {
  frame: ExecutionSnapshot | null;
  /** Previous stops of the recording, nearest first (for the grace window). */
  history: readonly ExecutionSnapshot[];
  requested: ViewMode | null;
}

export function buildViewGraph({ frame, history, requested }: GraphInput): ViewGraph {
  const view = resolveView(requested, frame);
  if (!frame) return { view, nodes: [], edges: [], isForest: false };

  const logical = view === "logical" ? logicalPayload(frame) : null;
  const source: Stabilized = logical
    ? { nodes: logical.nodes, edges: logical.edges, retainedNodes: new Set(), retainedEdges: new Set() }
    : withGrace(frame.graph, history.map((f) => f.graph));

  const nodes = source.nodes.filter((n) => !isNullAddress(n.id));
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const edges = drawableEdges(source.edges, new Set(byId.keys()));

  const releasedIds = new Set(nodes.filter((n) => releaseOf(n) !== null).map((n) => n.id));
  const referencedFromLive = new Set(edges.filter((e) => !releasedIds.has(e.source)).map((e) => e.target));

  const viewNodes = nodes.map((raw): ViewNode => {
    const kind = nodeKind(raw);
    const release = releaseOf(raw);
    const retained = source.retainedNodes.has(raw.id);
    const pointers = raw.pointers;
    const dangling = release !== null && (pointers.length > 0 || referencedFromLive.has(raw.id));
    const image = kind === "vertex" ? vertexSvg(vertexCard(raw, pointers)) : memoryCardSvg(memoryCard(raw, { release, retained, dangling, pointers }));
    return { ...topoNode(raw), raw, release, dangling, retained, leaked: raw.status === "leaked", leak: leakOf(raw), image };
  });

  const occurrences = new Map<string, number>();
  const parallel = new Map<string, number>();
  const viewEdges = edges.map((e): ViewEdge => {
    const key = rawEdgeKey(e);
    const n = occurrences.get(key) ?? 0;
    occurrences.set(key, n + 1);
    const pair = `${e.source}->${e.target}`;
    const ordinal = parallel.get(pair) ?? 0;
    parallel.set(pair, ordinal + 1);
    return {
      id: `${key}#${String(n)}`,
      source: e.source,
      target: e.target,
      label: edgeLabel(e),
      slot: edgeSlot(e, byId.get(e.source)),
      active: e.is_active_edge,
      metricLabel: e.active_metric_label,
      intoReleased: releasedIds.has(e.target) && !releasedIds.has(e.source),
      fromReleased: releasedIds.has(e.source),
      retained: source.retainedEdges.has(key),
      loop: e.source === e.target,
      labelOffset: labelOffset(e.source, e.target, ordinal),
    };
  });

  return { view, nodes: viewNodes, edges: viewEdges, isForest: logical?.is_forest ?? false };
}

/** Changes whenever the drawn structure changes (and only then): triggers a re-layout. */
export function structureKey(graph: ViewGraph): string {
  const nodes = graph.nodes.map((n) => `${n.id}:${String(n.image.height)}`).sort();
  // The slot decides which side a lone binary child is drawn on, so it is structure.
  const edges = graph.edges.map((e) => `${e.source}>${e.target}@${String(e.slot)}`).sort();
  return `${graph.view}|${nodes.join(",")}|${edges.join(",")}`;
}

/** Geometry-only view of the graph for the layout functions. */
export function layoutInput(graph: ViewGraph): { nodes: LayoutNode[]; edges: LayoutEdge[] } {
  return {
    nodes: graph.nodes.map((n) => ({ id: n.id, width: n.image.width, height: n.image.height, pointers: n.pointers, badgeWidth: badgeWidth(n) })),
    edges: graph.edges.map((e) => ({ source: e.source, target: e.target, label: e.label, slot: e.slot })),
  };
}

export interface FrameShape {
  view: ViewMode;
  strategy: Strategy;
  kind: TopologyKind;
}

/** View, topology kind and auto strategy of one recorded stop, without building cards (for smoothing). */
export function frameShape(frame: ExecutionSnapshot, requested: ViewMode | null, mode: LayoutMode): FrameShape | null {
  const view = resolveView(requested, frame);
  const logical = view === "logical" ? logicalPayload(frame) : null;
  const source = logical ?? frame.graph;
  const nodes = source.nodes.filter((n) => !isNullAddress(n.id)).map(topoNode);
  if (nodes.length === 0) return null;
  const edges = drawableEdges(source.edges, new Set(nodes.map((n) => n.id)));
  const topology = detectTopology(nodes, edges, { forest: logical?.is_forest ?? false });
  return { view, strategy: chooseStrategy(view, topology, mode), kind: topology.kind };
}

/** Shapes of the recorded stops within `radius` of `index` that show the same view. */
export function neighbourShapes(frames: readonly (ExecutionSnapshot | undefined)[], index: number, view: ViewMode, requested: ViewMode | null, mode: LayoutMode, radius = 2): FrameShape[] {
  const result: FrameShape[] = [];
  for (let i = index - radius; i <= index + radius; i++) {
    const frame = frames[i];
    if (i === index || !frame) continue;
    const found = frameShape(frame, requested, mode);
    if (found?.view === view) result.push(found);
  }
  return result;
}
