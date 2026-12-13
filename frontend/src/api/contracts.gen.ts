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
 * TraceLab wire contracts, schema version 6.
 */
export interface TraceLabContracts {
  traceEvent: TraceEventMessage;
  traceStart: TraceStartRequest;
  auditRequest: AuditRequest;
  auditResponse: AuditResponse;
  profileRequest: ProfileRequest;
  profileResponse: ProfileResponse;
  health: HealthResponse;
}
export interface ExecutionSnapshot {
  event: "snapshot";
  schema_version: 6;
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
  memory_warnings: MemoryWarning[];
  heap: HeapStats | null;
  stdout_delta: string | null;
  window: WindowOpening | null;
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
  status: "active" | "freed" | "leaked";
  fields: {
    [k: string]: unknown | undefined;
  };
  is_active: boolean;
  is_freed: boolean;
  is_dangling: boolean;
  pointers: string[];
  self_ref_order: string[];
  freed_via: ("free" | "tcache" | "realloc") | null;
  freed_by: string | null;
  allocation: AllocationSite | null;
  leak: LeakSite | null;
}
/**
 * Where a tracked heap block was allocated.
 */
export interface AllocationSite {
  line: number;
  function: string;
  size: number;
  step: number;
}
/**
 * Where and when a tracked heap block was lost.
 */
export interface LeakSite {
  line: number;
  function: string;
  step: number;
  kind: "definite" | "indirect";
  holder: string | null;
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
  hazards: {
    [k: string]: LocalHazard | undefined;
  };
  callers: CallerFrame[];
}
/**
 * Why a local's value is unsafe to use.
 *
 * ``dangling``: a pointer holding the address of a released heap block.
 * ``uaf_read`` / ``oob_read``: a value loaded through a pointer to a released block,
 * or from outside an array's bounds; it stays tagged until the variable is assigned
 * again or its frame returns.
 */
export interface LocalHazard {
  kind: "dangling" | "uaf_read" | "oob_read";
  address: string | null;
  freed_via: ("free" | "tcache" | "realloc") | null;
  line: number | null;
  expression: string | null;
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
  hazards: {
    [k: string]: LocalHazard | undefined;
  };
}
/**
 * A scalar local whose value was syntactically loaded from ``array[index]``.
 */
export interface ValueOrigin {
  array: string;
  index: number;
}
/**
 * A memory-safety violation committed by the line executed just before this stop.
 */
export interface MemoryWarning {
  kind: "use_after_free" | "out_of_bounds" | "leak";
  access: ("read" | "write") | null;
  line: number;
  function: string;
  expression: string;
  pointer: string;
  address: string | null;
  freed_via: ("free" | "tcache" | "realloc") | null;
  index: number | null;
  length: number | null;
  target: string | null;
  allocation: AllocationSite | null;
  leak_kind: ("definite" | "indirect") | null;
  last_reachable_step: number | null;
}
/**
 * Running heap counters of tracked blocks, sent on every snapshot.
 */
export interface HeapStats {
  live_bytes: number;
  live_blocks: number;
  total_allocated_bytes: number;
  total_allocs: number;
  total_freed_bytes: number;
  total_frees: number;
  leaked_bytes: number;
  leaked_blocks: number;
  peak_bytes: number;
  untracked_blocks: number;
  leak_check: "complete" | "truncated" | "inconclusive" | "untracked";
  lost_before_window_bytes: number;
  lost_before_window_blocks: number;
}
/**
 * Where a recording window opened: the ``hit``-th arrival at ``start_line``.
 */
export interface WindowOpening {
  start_line: number;
  hit: number;
}
export interface CompletedEvent {
  event: "completed";
  total_steps: number;
  exit_code: number | null;
  signal: string | null;
  stdout_delta: string | null;
  heap_exit: HeapExitReport | null;
  window: WindowOutcome | null;
}
/**
 * Categorised blocks alive at the normal exit of ``main``.
 */
export interface HeapExitReport {
  still_reachable_bytes: number;
  still_reachable_blocks: number;
  possibly_lost_bytes: number;
  possibly_lost_blocks: number;
  lost_bytes: number;
  lost_blocks: number;
  blocks: ExitBlock[];
}
/**
 * A tracked block still allocated when ``main`` returned.
 */
export interface ExitBlock {
  address: string;
  size: number;
  allocation: AllocationSite;
  state: "still_reachable" | "possibly_lost" | "lost";
}
/**
 * How a windowed run used its recording window, sent once on completion.
 */
export interface WindowOutcome {
  start_reached: boolean;
  stop_reached: boolean;
  stop_line: number | null;
  tail_fast_forwarded: boolean;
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
  window?: RecordingWindow | null;
}
/**
 * Record snapshots only between two bounds; the rest of the run is fast-forwarded.
 */
export interface RecordingWindow {
  start?: WindowBound | null;
  stop?: WindowBound | null;
}
/**
 * The ``hit``-th GDB breakpoint hit on source ``line`` since the program started
 * (a loop header is hit once, on entering the loop).
 */
export interface WindowBound {
  line: number;
  hit?: number;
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
  heap_sites: HeapSiteCost[];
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
  aux: ValgrindAux[];
  bytes_leaked: number;
  blocks_leaked: number;
  file: string;
  line: number;
  function: string;
  occurrences: number;
  stack: ValgrindFrame[];
}
/**
 * An auxiliary note of an error record and the stack that follows it, if any.
 */
export interface ValgrindAux {
  text: string;
  stack: ValgrindFrame[];
}
export interface ValgrindFrame {
  ip: string;
  fn: string;
  file: string;
  line: number;
  is_user_code: boolean;
}
/**
 * Heap cost charged to one user-source line that calls into the allocator or other code.
 */
export interface HeapSiteCost {
  file: string;
  line: number;
  function: string;
  callees: string[];
  cur_bytes: number;
  cur_blocks: number;
  total_bytes: number;
  total_blocks: number;
  freed_bytes: number;
  freed_blocks: number;
}
export interface ProfileRequest {
  code: string;
  stdin?: string | null;
  simulate_cache?: boolean;
  bind_now?: boolean;
}
export interface ProfileResponse {
  status: "completed" | "compile_error" | "timeout" | "error";
  compile_error: string | null;
  detail: string | null;
  exit_code: number | null;
  signal: string | null;
  stdout: string;
  stderr: string;
  log: string;
  complete: boolean;
  call_graph_reliable: boolean;
  bind_now: boolean;
  cache: CacheGeometry | null;
  totals: ProfileCosts;
  user_self: ProfileCosts;
  functions: FunctionCost[];
  functions_dropped: number;
  lines: LineCost[];
}
/**
 * The cache Callgrind simulated (reported back from its ``desc:`` headers).
 */
export interface CacheGeometry {
  simulated: true;
  levels: CacheLevel[];
}
export interface CacheLevel {
  name: "I1" | "D1" | "LL";
  size_bytes: number;
  line_bytes: number;
  associativity: number;
}
/**
 * Event counts; cache events stay ``0`` when the cache was not simulated.
 */
export interface ProfileCosts {
  ir: number;
  dr: number;
  dw: number;
  i1mr: number;
  d1mr: number;
  d1mw: number;
  ilmr: number;
  dlmr: number;
  dlmw: number;
}
export interface FunctionCost {
  name: string;
  file: string;
  is_user: boolean;
  calls: number;
  self_cost: ProfileCosts;
  inclusive_cost: ProfileCosts;
}
export interface LineCost {
  file: string;
  line: number;
  function: string;
  calls: number;
  self_cost: ProfileCosts;
  inclusive_cost: ProfileCosts;
}
export interface HealthResponse {
  status: "ok";
  service: "tracelab";
  version: string;
  schema_version: number;
  active_sessions: number;
  capacity: number;
}
