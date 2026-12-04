/* eslint-disable */
/**
 * Generated from the backend Pydantic wire contracts. Do not edit by hand:
 * run `make contracts` after changing backend/src/tracelab/contracts/.
 */

/**
 * Any message the server sends on the trace WebSocket.
 */
export type TraceEventMessage = ExecutionSnapshot | CompletedEvent | ErrorEvent | CompileErrorEvent;

/**
 * TraceLab wire contracts, schema version 2.
 */
export interface TraceLabContracts {
  traceEvent: TraceEventMessage;
  traceStart: TraceStartRequest;
  auditRequest: AuditRequest;
  auditResponse: AuditResponse;
  health: HealthResponse;
}
export interface ExecutionSnapshot {
  event: "snapshot";
  schema_version: 2;
  step: number;
  line: number;
  source_file: string;
  call_stack: string[];
  arrays: ArraySnapshot[];
  graph: GraphSnapshot;
  logical_graph: LogicalGraphPayload | null;
  stack_frames: StackFrames;
  value_origins: {
    [k: string]: ValueOrigin | undefined;
  };
  stdout_delta: string | null;
  status: "running";
}
export interface ArraySnapshot {
  name: string;
  type: string;
  kind: "array" | "matrix";
  element_type: string;
  is_compound: boolean;
  capacity: number | null;
  elements: (number | string | CompoundElement)[];
  dimensions: number[] | null;
  rows: (number | string)[][] | null;
  access: MatrixAccess | null;
  active_indices: {
    [k: string]: number | undefined;
  };
  frame_depth: number;
}
/**
 * One struct element of an array of value structs (scalar fields only).
 */
export interface CompoundElement {
  fields: {
    [k: string]: number | string | undefined;
  };
  label: string;
  value: number | string;
  secondary: string;
  address: string | null;
}
/**
 * Syntactically resolved ``m[row][col]`` access on the current line/function.
 */
export interface MatrixAccess {
  row_var: string | null;
  row_val: number | null;
  col_var: string | null;
  col_val: number | null;
  target_repr: string | null;
}
export interface GraphSnapshot {
  nodes: GraphNode[];
  edges: GraphEdge[];
  logical_graph: LogicalGraphPayload | null;
}
export interface GraphNode {
  id: string;
  type: string;
  c_type: string;
  label: string;
  status: "active" | "freed";
  fields: {
    [k: string]: unknown | undefined;
  };
  is_active: boolean;
  is_freed: boolean;
  is_dangling: boolean;
  pointers: string[];
  self_ref_order: string[];
  freed_via: ("free" | "tcache") | null;
  freed_by: string | null;
}
export interface GraphEdge {
  source: string;
  target: string;
  label: string;
  field_order_idx: number;
  directed: boolean;
  is_active_edge: boolean;
  active_metric_label: string | null;
}
export interface LogicalGraphPayload {
  nodes: GraphNode[];
  edges: GraphEdge[];
  is_forest: boolean;
}
export interface StackFrames {
  locals: {
    [k: string]: number | string | undefined;
  };
  callers: CallerFrame[];
}
/**
 * A suspended caller on the user call stack and its scope-filtered locals.
 */
export interface CallerFrame {
  depth: number;
  function: string;
  line: number | null;
  locals: {
    [k: string]: number | string | undefined;
  };
}
/**
 * A scalar local whose value was syntactically loaded from ``array[index]``.
 */
export interface ValueOrigin {
  array: string;
  index: number;
}
export interface CompletedEvent {
  event: "completed";
  total_steps: number;
  exit_code: number | null;
  signal: string | null;
  stdout_delta: string | null;
}
export interface ErrorEvent {
  event: "error";
  error_type: string;
  detail: string;
}
export interface CompileErrorEvent {
  event: "compile_error";
  stderr: string;
}
export interface TraceStartRequest {
  action?: "start";
  code: string;
  stdin?: string | null;
  trace_mode?: "into" | "over";
}
export interface AuditRequest {
  code: string;
  stdin?: string | null;
}
export interface AuditResponse {
  status: "completed" | "compile_error" | "timeout" | "error";
  is_clean: boolean;
  compile_error: string | null;
  detail: string | null;
  exit_code: number | null;
  signal: string | null;
  stdout: string;
  stderr: string;
  log: string;
  heap_summary: HeapSummary;
  leak_summary: LeakSummary;
  errors: ValgrindDiagnostic[];
}
export interface HeapSummary {
  in_use_at_exit_bytes: number;
  in_use_at_exit_blocks: number;
  total_allocs: number;
  total_frees: number;
  total_bytes_allocated: number;
}
export interface LeakSummary {
  definitely_lost_bytes: number;
  definitely_lost_blocks: number;
  indirectly_lost_bytes: number;
  indirectly_lost_blocks: number;
  possibly_lost_bytes: number;
  possibly_lost_blocks: number;
  still_reachable_bytes: number;
  still_reachable_blocks: number;
  suppressed_bytes: number;
  suppressed_blocks: number;
}
/**
 * One Memcheck error record. Leak records have ``kind`` starting with ``Leak_``.
 */
export interface ValgrindDiagnostic {
  id: string;
  kind: string;
  what: string;
  auxwhat: string[];
  bytes_leaked: number;
  blocks_leaked: number;
  file: string;
  line: number;
  function: string;
  occurrences: number;
  stack: ValgrindFrame[];
}
export interface ValgrindFrame {
  ip: string;
  fn: string;
  file: string;
  line: number;
  is_user_code: boolean;
}
export interface HealthResponse {
  status: "ok";
  service: "tracelab";
  version: string;
  schema_version: number;
  active_sessions: number;
  capacity: number;
}
