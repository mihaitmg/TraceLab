/**
 * Recording format v1: a finished (or stopped) trace saved as one JSON file, replayable
 * without a backend. The envelope names its own format version and the wire schema of
 * every frame; frames are stored verbatim as the server sent them.
 *
 * `parseRecording` treats the file as untrusted. It checks, in order: size, JSON,
 * `format`, `version`, `schema_version`, the envelope fields, the top-level shape of every
 * frame, its logical projections included (the first fault names its field path), and
 * every field of the terminal event, so a malformed file never reaches the views (or
 * half-replaces the workspace). Unknown envelope keys are dropped, so additive fields
 * need no version bump; a truncated file is invalid JSON, never a shorter trace.
 */
import { type ExecutionSnapshot, MAX_WINDOW_HIT, type RecordingWindow, SCHEMA_VERSION, type TerminalEvent, type TraceMode } from "./contracts";

export const RECORDING_FORMAT = "tracelab.recording";
export const RECORDING_VERSION = 1;
export const MAX_RECORDING_BYTES = 64 * 1024 * 1024;
/** Older wire schemas a recording may carry; `upgradeFrame` brings their frames to the current one. */
export const LEGACY_SCHEMA_VERSIONS = [4, 5] as const;

export type RecordingStatus = "completed" | "failed" | "cancelled";

export interface RecordingSource {
  name: string;
  code: string;
}

export interface TraceRecording {
  format: typeof RECORDING_FORMAT;
  version: typeof RECORDING_VERSION;
  schema_version: typeof SCHEMA_VERSION;
  created_at: string;
  sources: RecordingSource[];
  stdin: string | null;
  preset_id: string | null;
  trace_mode: TraceMode;
  /** The recording window of the request that produced it (so *Rerun* repeats it). */
  window: RecordingWindow | null;
  status: RecordingStatus;
  frames: ExecutionSnapshot[];
  terminal: TerminalEvent | null;
}

export class RecordingError extends Error {
  override readonly name: string = "RecordingError";
}

const TRACE_MODES = { into: true, over: true } satisfies Record<TraceMode, true>;
const STATUSES = { completed: true, failed: true, cancelled: true } satisfies Record<RecordingStatus, true>;
const TERMINAL_EVENTS = { completed: true, error: true, compile_error: true } satisfies Record<TerminalEvent["event"], true>;

export function buildRecording(input: {
  sources: RecordingSource[];
  stdin: string | null;
  presetId: string | null;
  traceMode: TraceMode;
  window: RecordingWindow | null;
  status: RecordingStatus;
  frames: readonly ExecutionSnapshot[];
  terminal: TerminalEvent | null;
  now: Date;
}): TraceRecording {
  return {
    format: RECORDING_FORMAT,
    version: RECORDING_VERSION,
    schema_version: SCHEMA_VERSION,
    created_at: input.now.toISOString(),
    sources: input.sources.map(({ name, code }) => ({ name, code })),
    stdin: input.stdin,
    preset_id: input.presetId,
    trace_mode: input.traceMode,
    window: input.window,
    status: input.status,
    frames: [...input.frames],
    terminal: input.terminal,
  };
}

/** Compact JSON: recordings are large and read by machines. */
export function serializeRecording(recording: TraceRecording): string {
  return JSON.stringify(recording);
}

export function parseRecording(text: string): TraceRecording {
  if (exceedsUtf8Bytes(text, MAX_RECORDING_BYTES)) throw new RecordingError("This recording is larger than 64 MiB.");
  let payload: unknown;
  try {
    payload = JSON.parse(text);
  } catch {
    throw new RecordingError("This file is not valid JSON.");
  }
  if (!isRecord(payload) || payload.format !== RECORDING_FORMAT) throw new RecordingError("This file is not a TraceLab recording.");
  const { version } = payload;
  if (version !== RECORDING_VERSION) {
    if (typeof version === "number" && Number.isInteger(version) && version > RECORDING_VERSION) {
      throw new RecordingError(`This recording uses format version ${String(version)}; this TraceLab reads version ${String(RECORDING_VERSION)}. Update TraceLab to open it.`);
    }
    throw new RecordingError("This file is not a TraceLab recording.");
  }
  const schema = payload.schema_version;
  if (!isAcceptedSchema(schema)) {
    const shown = typeof schema === "number" || typeof schema === "string" ? String(schema) : "?";
    throw new RecordingError(`This recording was made with wire schema v${shown}; this TraceLab reads v${String(SCHEMA_VERSION)}. Re-record it from its source.`);
  }

  const { created_at, sources, stdin, preset_id, trace_mode, status, frames, terminal } = payload;
  const recordingWindow = payload.window ?? null; // added with wire schema v6: absent before
  if (!(recordingWindow === null || isWindow(recordingWindow))) throw malformed("window");
  if (typeof created_at !== "string") throw malformed("created_at");
  if (!isSourceList(sources)) throw malformed("sources");
  if (!isNullableString(stdin)) throw malformed("stdin");
  if (!isNullableString(preset_id)) throw malformed("preset_id");
  if (!isKey(TRACE_MODES, trace_mode)) throw malformed("trace_mode");
  if (!isKey(STATUSES, status)) throw malformed("status");
  if (!isList(frames)) throw malformed("frames");
  if (frames.length === 0) throw new RecordingError("This recording has no steps.");
  const upgraded: unknown[] = [];
  for (const [index, frame] of frames.entries()) {
    const current = isRecord(frame) && isLegacySchema(frame.schema_version) ? upgradeFrame(frame) : frame;
    const fault = frameFault(current);
    if (fault !== null) throw new RecordingError(`Step ${String(index + 1)} of this recording is malformed (${fault}).`);
    upgraded.push(current);
  }
  if (!(terminal === null || (isRecord(terminal) && isKey(TERMINAL_EVENTS, terminal.event)))) throw malformed("terminal");
  const upgradedTerminal = isLegacySchema(schema) && isRecord(terminal) && terminal.event === "completed" ? { heap_exit: null, window: null, ...terminal } : terminal;
  const endFault = upgradedTerminal === null ? null : terminalFault(upgradedTerminal);
  if (endFault !== null) throw malformed(`terminal.${endFault}`);

  return {
    format: RECORDING_FORMAT,
    version: RECORDING_VERSION,
    schema_version: SCHEMA_VERSION,
    created_at,
    sources: sources.map(({ name, code }) => ({ name, code })),
    stdin,
    preset_id,
    trace_mode,
    window: recordingWindow,
    status,
    // Shapes checked above; frames stay verbatim, as the live trace would hold them.
    frames: upgraded as ExecutionSnapshot[],
    terminal: upgradedTerminal as TerminalEvent | null,
  };
}

function isLegacySchema(schema: unknown): boolean {
  return LEGACY_SCHEMA_VERSIONS.some((legacy) => legacy === schema);
}

function isAcceptedSchema(schema: unknown): boolean {
  return schema === SCHEMA_VERSION || isLegacySchema(schema);
}

/** Bring a frame of any legacy wire schema to the current one, one version at a time. */
export function upgradeFrame(frame: Record<string, unknown>): ExecutionSnapshot {
  const v5 = frame.schema_version === 4 ? upgradeV4toV5(frame) : frame;
  return upgradeV5toV6(v5) as unknown as ExecutionSnapshot;
}

/**
 * v4 -> v5: heap accounting and the leak fields did not exist, so they read as "not
 * recorded" (`null`). Parts that are not the expected shape are left alone for
 * `frameFault` to name.
 */
export function upgradeV4toV5(frame: Record<string, unknown>): Record<string, unknown> {
  const graph = isRecord(frame.graph) ? { ...frame.graph, nodes: isList(frame.graph.nodes) ? frame.graph.nodes.map(upgradeNode) : frame.graph.nodes } : frame.graph;
  const warnings = isList(frame.memory_warnings) ? frame.memory_warnings.map(upgradeWarning) : frame.memory_warnings;
  return { ...frame, schema_version: 5, graph, memory_warnings: warnings, heap: null };
}

/** v5 -> v6: no recording window, and nothing was lost before one. */
export function upgradeV5toV6(frame: Record<string, unknown>): Record<string, unknown> {
  const heap = isRecord(frame.heap) ? { lost_before_window_bytes: 0, lost_before_window_blocks: 0, ...frame.heap } : frame.heap;
  return { ...frame, schema_version: 6, heap, window: null };
}

function upgradeNode(node: unknown): unknown {
  return isRecord(node) ? { allocation: null, leak: null, ...node } : node;
}

function upgradeWarning(warning: unknown): unknown {
  return isRecord(warning) ? { allocation: null, leak_kind: null, last_reachable_step: null, ...warning } : warning;
}

/** `tracelab-<preset or "program">-YYYYMMDD-HHMMSS.tracelab.json`, in UTC. */
export function recordingFileName(recording: TraceRecording): string {
  const label = (recording.preset_id ?? "program").replace(/[^A-Za-z0-9_-]+/g, "-");
  const at = new Date(recording.created_at);
  const stamp = Number.isNaN(at.getTime()) ? "undated" : at.toISOString().replace(/\.\d+Z$/, "").replace(/-|:/g, "").replace("T", "-");
  return `tracelab-${label}-${stamp}.tracelab.json`;
}

function malformed(field: string): RecordingError {
  return new RecordingError(`This recording is malformed (${field}).`);
}

/** The first field of a frame that does not have its wire shape, or null. */
function frameFault(frame: unknown): string | null {
  if (!isRecord(frame)) return "frame";
  if (frame.event !== "snapshot") return "event";
  if (frame.schema_version !== SCHEMA_VERSION) return "schema_version";
  if (!(frame.heap === null || isRecord(frame.heap))) return "heap";
  if (!(frame.window === null || isRecord(frame.window))) return "window";
  if (!isInteger(frame.step)) return "step";
  if (!isInteger(frame.line) || frame.line < 0) return "line";
  if (typeof frame.source_file !== "string") return "source_file";
  if (!isList(frame.call_stack) || !frame.call_stack.every((name) => typeof name === "string")) return "call_stack";
  if (!isList(frame.arrays)) return "arrays";
  if (!isRecord(frame.graph)) return "graph";
  if (!isList(frame.graph.nodes)) return "graph.nodes";
  if (!isList(frame.graph.edges)) return "graph.edges";
  const nestedLogical = logicalGraphFault(frame.graph.logical_graph);
  if (nestedLogical !== null) return `graph.${nestedLogical}`;
  const logical = logicalGraphFault(frame.logical_graph);
  if (logical !== null) return logical;
  const stackFault = stackFramesFault(frame.stack_frames);
  if (stackFault !== null) return stackFault;
  if (!isRecord(frame.value_origins)) return "value_origins";
  if (!isList(frame.memory_warnings)) return "memory_warnings";
  if (!isNullableString(frame.stdout_delta)) return "stdout_delta";
  return null;
}

/** A logical projection is absent (wire schemas before it), null, or `{nodes, edges, is_forest}`. */
function logicalGraphFault(logical: unknown): string | null {
  if (logical === undefined || logical === null) return null;
  if (!isRecord(logical)) return "logical_graph";
  if (!isList(logical.nodes)) return "logical_graph.nodes";
  if (!isList(logical.edges)) return "logical_graph.edges";
  if (typeof logical.is_forest !== "boolean") return "logical_graph.is_forest";
  return null;
}

/** The first field of a terminal event (kind already checked) without its wire shape, or null. */
function terminalFault(terminal: Record<string, unknown>): string | null {
  if (terminal.event === "completed") {
    if (!isInteger(terminal.total_steps)) return "total_steps";
    if (!(terminal.exit_code === null || isInteger(terminal.exit_code))) return "exit_code";
    if (!isNullableString(terminal.signal)) return "signal";
    if (!isNullableString(terminal.stdout_delta)) return "stdout_delta";
    if (!(terminal.heap_exit === null || isRecord(terminal.heap_exit))) return "heap_exit";
    if (!(terminal.window === null || isRecord(terminal.window))) return "window";
    return null;
  }
  if (terminal.event === "error") {
    if (typeof terminal.error_type !== "string") return "error_type";
    if (typeof terminal.detail !== "string") return "detail";
    return null;
  }
  return typeof terminal.stderr === "string" ? null : "stderr";
}

function stackFramesFault(stack: unknown): string | null {
  if (!isRecord(stack)) return "stack_frames";
  if (!isRecord(stack.locals)) return "stack_frames.locals";
  if (!isRecord(stack.hazards)) return "stack_frames.hazards";
  if (!isList(stack.callers)) return "stack_frames.callers";
  for (const [index, caller] of stack.callers.entries()) {
    const path = `stack_frames.callers[${String(index)}]`;
    if (!isRecord(caller)) return path;
    if (!isInteger(caller.depth)) return `${path}.depth`;
    if (typeof caller.function !== "string") return `${path}.function`;
    if (!(caller.line === null || isInteger(caller.line))) return `${path}.line`;
    if (!isRecord(caller.locals)) return `${path}.locals`;
    if (!isRecord(caller.hazards)) return `${path}.hazards`;
  }
  return null;
}

function isWindowBound(value: unknown): boolean {
  return value === null || value === undefined || (isRecord(value) && isInteger(value.line) && value.line >= 1 && (value.hit === undefined || (isInteger(value.hit) && value.hit >= 1 && value.hit <= MAX_WINDOW_HIT)));
}

function isWindow(value: unknown): value is RecordingWindow {
  return isRecord(value) && isWindowBound(value.start) && isWindowBound(value.stop) && (isRecord(value.start) || isRecord(value.stop));
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isList(value: unknown): value is readonly unknown[] {
  return Array.isArray(value);
}

function isInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value);
}

function isNullableString(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

function isKey<K extends string>(table: Record<K, true>, value: unknown): value is K {
  return typeof value === "string" && Object.hasOwn(table, value);
}

function isSourceList(value: unknown): value is readonly RecordingSource[] {
  return isList(value) && value.length > 0 && value.every((source) => isRecord(source) && typeof source.name === "string" && source.name !== "" && typeof source.code === "string");
}

/** UTF-8 size above `limit`, counted without encoding a copy of a possibly huge string. */
function exceedsUtf8Bytes(text: string, limit: number): boolean {
  if (text.length > limit) return true; // every UTF-16 unit takes at least one byte
  if (text.length * 3 <= limit) return false; // and at most three
  let bytes = 0;
  for (let i = 0; i < text.length; i++) {
    const unit = text.charCodeAt(i);
    if (unit < 0x80) bytes += 1;
    else if (unit < 0x800) bytes += 2;
    else if (unit >= 0xd800 && unit <= 0xdbff && i + 1 < text.length) {
      bytes += 4; // a surrogate pair: one 4-byte code point for two units
      i++;
    } else bytes += 3;
    if (bytes > limit) return true;
  }
  return false;
}
