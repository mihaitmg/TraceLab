/** Test helpers: recorded graph snapshots and their view models. */
import type { ExecutionSnapshot, GraphEdge, GraphNode } from "../api/contracts";
import recorded from "./fixtures/graphSnapshots.json";
import { buildViewGraph, type ViewGraph, type ViewMode } from "../features/graph/graphModel";
export { layoutInput } from "../features/graph/graphModel";
import { detectTopology, type Topology } from "../features/graph/topology";

/** Snapshots recorded from real `TraceEngine` runs over the graph presets. */
export const graphFrames = recorded as unknown as Record<string, ExecutionSnapshot>;

export function graphFrame(name: string): ExecutionSnapshot {
  const frame = graphFrames[name];
  if (!frame) throw new Error(`missing graph fixture ${name}`);
  return frame;
}

export function viewOf(name: string, view: ViewMode = "physical", history: readonly ExecutionSnapshot[] = []): ViewGraph {
  return buildViewGraph({ frame: graphFrame(name), history, requested: view });
}

export function topologyOf(graph: ViewGraph): Topology {
  return detectTopology(graph.nodes, graph.edges, { forest: graph.isForest });
}

export function heapNode(id: string, overrides: Partial<GraphNode> = {}): GraphNode {
  return {
    id,
    type: "struct Item",
    c_type: "struct Item",
    label: "Item",
    status: "active",
    fields: { value: 1, link: "NULL" },
    is_active: false,
    is_freed: false,
    is_dangling: false,
    pointers: [],
    self_ref_order: ["link"],
    freed_via: null,
    freed_by: null,
    allocation: null,
    leak: null,
    ...overrides,
  };
}

export function link(source: string, target: string, label = "link", overrides: Partial<GraphEdge> = {}): GraphEdge {
  return { source, target, label, field_order_idx: 1, directed: true, is_active_edge: false, active_metric_label: null, ...overrides };
}
