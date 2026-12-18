/**
 * Friendly names and runtime guards over the generated wire contracts.
 * `contracts.gen.ts` is the single source of truth; nothing here redefines a shape.
 */
import type {
  ArraySnapshot,
  AllocationSite,
  ExitBlock,
  HeapExitReport,
  HeapSiteCost,
  HeapStats,
  LeakSite,
  ValgrindAux,
  AuditRequest,
  AuditResponse,
  CacheGeometry,
  CacheLevel,
  FunctionCost,
  LineCost,
  ProfileCosts,
  ProfileRequest,
  ProfileResponse,
  HeapSummary,
  LeakSummary,
  ValgrindDiagnostic,
  ValgrindFrame,
  CallerFrame,
  CompileErrorEvent,
  CompletedEvent,
  CompoundElement,
  ErrorEvent,
  ExecutionSnapshot,
  GraphEdge,
  GraphNode,
  LocalHazard,
  LogicalGraphPayload,
  MatrixAccess,
  MemoryWarning,
  TraceEventMessage,
  TraceStartRequest,
  ValueOrigin,
  RecordingWindow,
  WindowBound,
  WindowOpening,
  WindowOutcome,
} from "./contracts.gen";

export type {
  ArraySnapshot,
  AllocationSite,
  ExitBlock,
  HeapExitReport,
  HeapSiteCost,
  HeapStats,
  LeakSite,
  ValgrindAux,
  AuditRequest,
  AuditResponse,
  CacheGeometry,
  CacheLevel,
  FunctionCost,
  LineCost,
  ProfileCosts,
  ProfileRequest,
  ProfileResponse,
  HeapSummary,
  LeakSummary,
  ValgrindDiagnostic,
  ValgrindFrame,
  CallerFrame,
  CompileErrorEvent,
  CompletedEvent,
  CompoundElement,
  ErrorEvent,
  ExecutionSnapshot,
  GraphEdge,
  GraphNode,
  LocalHazard,
  LogicalGraphPayload,
  MatrixAccess,
  MemoryWarning,
  TraceEventMessage,
  TraceStartRequest,
  ValueOrigin,
  RecordingWindow,
  WindowBound,
  WindowOpening,
  WindowOutcome,
};

export type TraceMode = NonNullable<TraceStartRequest["trace_mode"]>;
export type Scalar = number | string;
export type ArrayElement = ArraySnapshot["elements"][number];
export type TerminalEvent = CompletedEvent | ErrorEvent | CompileErrorEvent;

/** The wire schema version this frontend was built against (backend `SCHEMA_VERSION`). */
export const SCHEMA_VERSION = 6;

/** Largest `WindowBound.hit` the backend accepts (`contracts/protocol.py`). */
export const MAX_WINDOW_HIT = 1_000_000;
/** `error_type` of the error event synthesized when a snapshot has another schema version. */
export const SCHEMA_MISMATCH = "SchemaMismatch";

const EVENT_KINDS = new Set<string>(["snapshot", "completed", "error", "compile_error"]);

export function isTerminalEvent(event: TraceEventMessage): event is TerminalEvent {
  return event.event !== "snapshot";
}

/** `null` is accepted: elements of an imported recording are not validated one by one. */
export function isCompoundElement(element: ArrayElement | null): element is CompoundElement {
  return element !== null && typeof element === "object";
}

export class ProtocolError extends Error {
  override readonly name: string = "ProtocolError";
}

/**
 * How to describe a snapshot of another wire version. An older backend is the usual
 * cause (not restarted after an update); a newer one means this tab is outdated.
 */
export function schemaMismatchMessage(received: unknown): string {
  const shown = typeof received === "number" || typeof received === "string" ? `v${String(received)}` : "v?";
  const newer = typeof received === "number" && received > SCHEMA_VERSION;
  const remedy = newer ? "reload the page to load the matching frontend" : "restart the backend server";
  return `Backend wire schema ${shown} does not match frontend v${String(SCHEMA_VERSION)} — ${remedy}`;
}

/** A snapshot whose `schema_version` is not {@link SCHEMA_VERSION}: never rendered. */
export class SchemaMismatchError extends ProtocolError {
  override readonly name: string = SCHEMA_MISMATCH;
  readonly received: unknown;

  constructor(received: unknown) {
    super(schemaMismatchMessage(received));
    this.received = received;
  }
}

/**
 * Parse one server frame. Only the discriminator and schema version are checked at
 * runtime: the server validates every model with Pydantic before sending it, and a
 * snapshot of another version throws {@link SchemaMismatchError} instead of reaching
 * views that would misread it.
 */
export function parseTraceEvent(raw: string): TraceEventMessage {
  let payload: unknown;
  try {
    payload = JSON.parse(raw);
  } catch {
    throw new ProtocolError("The server sent a frame that is not valid JSON.");
  }
  if (typeof payload !== "object" || payload === null || Array.isArray(payload)) {
    throw new ProtocolError("The server sent a frame that is not a JSON object.");
  }
  const kind = (payload as { event?: unknown }).event;
  if (typeof kind !== "string" || !EVENT_KINDS.has(kind)) {
    throw new ProtocolError(`Unknown trace event kind: ${JSON.stringify(kind)}.`);
  }
  if (kind === "snapshot") {
    const version = (payload as { schema_version?: unknown }).schema_version;
    if (version !== SCHEMA_VERSION) throw new SchemaMismatchError(version);
  }
  return payload as TraceEventMessage;
}
