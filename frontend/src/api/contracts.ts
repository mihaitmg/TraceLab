/**
 * Friendly names and runtime guards over the generated wire contracts.
 * `contracts.gen.ts` is the single source of truth; nothing here redefines a shape.
 */
import type {
  ArraySnapshot,
  AuditRequest,
  AuditResponse,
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
  LogicalGraphPayload,
  MatrixAccess,
  TraceEventMessage,
  TraceStartRequest,
  ValueOrigin,
} from "./contracts.gen";

export type {
  ArraySnapshot,
  AuditRequest,
  AuditResponse,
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
  LogicalGraphPayload,
  MatrixAccess,
  TraceEventMessage,
  TraceStartRequest,
  ValueOrigin,
};

export type TraceMode = NonNullable<TraceStartRequest["trace_mode"]>;
export type Scalar = number | string;
export type ArrayElement = ArraySnapshot["elements"][number];
export type TerminalEvent = CompletedEvent | ErrorEvent | CompileErrorEvent;

export const SCHEMA_VERSION = 2;

const EVENT_KINDS = new Set<string>(["snapshot", "completed", "error", "compile_error"]);

export function isTerminalEvent(event: TraceEventMessage): event is TerminalEvent {
  return event.event !== "snapshot";
}

export function isCompoundElement(element: ArrayElement): element is CompoundElement {
  return typeof element === "object";
}

export class ProtocolError extends Error {
  override readonly name = "ProtocolError";
}

/**
 * Parse one server frame. Only the discriminator and schema version are checked at
 * runtime: the server validates every model with Pydantic before sending it.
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
    if (version !== SCHEMA_VERSION) {
      throw new ProtocolError(
        `Snapshot schema version ${JSON.stringify(version)} does not match client version ${SCHEMA_VERSION}.`,
      );
    }
  }
  return payload as TraceEventMessage;
}
