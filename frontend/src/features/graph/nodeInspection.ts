/**
 * What the selected-node inspector shows: full address, C type, lifecycle state, every
 * field, and everything that references the node (stack locals and struct fields).
 * Pure, so every state is unit-testable; it reads only the view graph.
 */
import { shortAddress, sourcePlace } from "../../lib/format";
import { fieldRows, type FieldRow } from "./fieldRows";
import type { ViewGraph, ViewNode } from "./graphModel";
import { statusText } from "./graphText";

export type Lifecycle = "LIVE" | "FREED" | "DANGLING" | "TCACHE" | "LEAKED";

/** A source site the inspector links to (it reveals `line` in the editor). */
export interface SiteLink {
  text: string;
  /** The source line to reveal; ``null`` when the site has no line in the user's code. */
  line: number | null;
}

export interface IncomingReference {
  /** Node id of the referencing block or vertex (selectable). */
  sourceId: string;
  /** Short display name of the source: `0x…4052a0`, `Node 2`. */
  source: string;
  /** The real C field (or projected edge) label: `left`, `adj[1]`, `weight: 4`. */
  field: string;
  active: boolean;
  /** The reference is stored inside a released block. */
  fromReleased: boolean;
}

export interface InspectorField extends FieldRow {
  /** Id of the drawn node this pointer field targets, when it is on the canvas. */
  targetId: string | null;
}

export interface NodeInspection {
  heading: string;
  /** Full block address (`0x4052a0`), or `null` for projected vertices and index slots. */
  address: string | null;
  typeName: string;
  states: Lifecycle[];
  note: string;
  fields: InspectorField[];
  /** Stack variables and table slots pointing here (`head`, `nodes[3]`, `e→`). */
  locals: readonly string[];
  incoming: IncomingReference[];
  /** Where a tracked block was allocated. */
  origin: SiteLink | null;
  /** Where a leaked block lost its last reference. */
  loss: SiteLink | null;
}

const HEX = /^0x[0-9a-f]+$/i;

function canonical(address: string): string {
  return HEX.test(address) ? `0x${BigInt(address).toString(16)}` : address;
}

export function lifecycleOf(node: Pick<ViewNode, "release" | "dangling"> & Partial<Pick<ViewNode, "leaked">>): Lifecycle[] {
  if (node.leaked) return ["LEAKED"];
  const states: Lifecycle[] = [node.release === null ? "LIVE" : node.release === "tcache" ? "TCACHE" : "FREED"];
  if (node.dangling) states.push("DANGLING");
  return states;
}

function vertexIndex(node: ViewNode): string {
  const raw = node.raw.fields.vertex;
  return typeof raw === "number" || typeof raw === "string" ? String(raw) : node.id.replace(/^\D+/, "");
}

/** Short name of a node for reference lists. */
export function nodeName(node: ViewNode): string {
  if (node.kind === "vertex") return `Node ${vertexIndex(node)}`;
  if (HEX.test(node.id)) return shortAddress(node.id);
  return node.raw.label || node.id;
}

function typeLabel(node: ViewNode): string {
  if (node.kind === "vertex") return "logical vertex";
  if (node.kind === "index") return "index slot";
  return node.raw.c_type || node.raw.type || "struct";
}

function originOf(node: ViewNode): SiteLink | null {
  const a = node.raw.allocation;
  if (!a) return null;
  return { text: `Allocated at ${sourcePlace(a.line, a.function)} · ${String(a.size)} B · step ${String(a.step)}`, line: a.line > 0 ? a.line : null };
}

function lossOf(node: ViewNode): SiteLink | null {
  const leak = node.leak;
  if (!leak) return null;
  const holder = leak.holder ? ` · last held by ${leak.holder}` : "";
  // The backend sends line 0 and step 0 for a block lost before the recording window opened.
  if (leak.step === 0 && leak.line <= 0) return { text: `Lost before the recording window opened${holder}`, line: null };
  return { text: `Lost at ${sourcePlace(leak.line, leak.function)} · step ${String(leak.step)}${holder}`, line: leak.line > 0 ? leak.line : null };
}

export function inspectNode(node: ViewNode, graph: Pick<ViewGraph, "nodes" | "edges">): NodeInspection {
  const byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const byAddress = new Map(graph.nodes.filter((n) => HEX.test(n.id)).map((n) => [canonical(n.id), n.id]));
  const incoming = graph.edges
    .filter((e) => e.target === node.id)
    .map((e): IncomingReference => {
      const source = byId.get(e.source);
      return { sourceId: e.source, source: source ? nodeName(source) : e.source, field: e.label, active: e.active, fromReleased: e.fromReleased };
    });
  const fields = fieldRows(node.raw.fields).map((row): InspectorField => ({
    ...row,
    targetId: row.kind === "pointer" ? (byAddress.get(canonical(row.value)) ?? null) : null,
  }));
  const address = HEX.test(node.id) ? node.id : null;
  return {
    heading: node.kind === "vertex" ? nodeName(node) : (address ?? nodeName(node)),
    address,
    typeName: typeLabel(node),
    states: lifecycleOf(node),
    note: statusText(node),
    fields,
    locals: node.pointers,
    incoming,
    origin: originOf(node),
    loss: lossOf(node),
  };
}
