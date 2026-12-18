/**
 * Export the loaded trace as a recording file, and import one: read it (size first, then
 * the strict parser), swap its source into the editor, and load its frames. Importing
 * asks before it overwrites code the user wrote or ends a running trace; any refusal is a
 * `RecordingError` whose message the failure banner shows as is. The last import started
 * wins: a file being read or a demo recording being downloaded gives way to a newer one,
 * and to a live trace started after it.
 */
import {
  buildRecording,
  MAX_RECORDING_BYTES,
  parseRecording,
  RecordingError,
  recordingFileName,
  serializeRecording,
  type TraceRecording,
} from "../../api/recording";
import { downloadBlob } from "../../lib/download";
import { findPreset } from "../../presets";
import { selectIsLive, traceStore, type TraceState } from "../../session/traceStore";
import { type WorkspaceState, workspaceStore } from "../../session/workspaceStore";

export const REPLACE_CODE_MESSAGE = "Importing replaces the code in the editor with the recording's source. Continue?";
export const REPLACE_RUN_MESSAGE = "A trace is running; importing the recording stops it. Continue?";

let pendingImport: AbortController | null = null;

/**
 * Starts an import (a file pick, a demo download) and aborts the one still in flight. Its
 * signal aborts once a newer import starts: check it after every `await`.
 */
export function beginImport(): AbortSignal {
  pendingImport?.abort();
  pendingImport = new AbortController();
  return pendingImport.signal;
}

/** Drops the import still in flight, if any: its result will not be loaded. */
export function cancelImport(): void {
  pendingImport?.abort();
  pendingImport = null;
}

// Every live start (Run, Retry, the report's auto-run) enters `connecting`; the trace
// store cannot reach this feature, so the import listens. An import still being read
// would otherwise replace that trace, even after it completed.
traceStore.subscribe((state, previous) => {
  if (state.status === "connecting" && previous.status !== "connecting") cancelImport();
});

/** A finished, failed or stopped trace with a known request can be exported. */
export function canExport(trace: TraceState): boolean {
  return !selectIsLive(trace) && trace.frames.length > 0 && trace.lastRequest !== null;
}

export function currentRecording(trace: TraceState, workspace: Pick<WorkspaceState, "code" | "presetId" | "sourceName">, now: Date = new Date()): TraceRecording | null {
  const request = trace.lastRequest;
  const { status } = trace;
  if (!canExport(trace) || request === null || (status !== "completed" && status !== "failed" && status !== "cancelled")) return null;
  return buildRecording({
    // The traced source is the request's; the editor holds it too while a trace is loaded.
    sources: [{ name: workspace.sourceName, code: request.code }],
    stdin: request.stdin ?? null,
    presetId: workspace.code === request.code ? workspace.presetId : null,
    traceMode: request.trace_mode ?? trace.traceMode,
    window: request.window ?? null,
    status,
    frames: trace.frames,
    terminal: trace.terminal,
    now,
  });
}

export function downloadRecording(recording: TraceRecording, doc: Document = document): void {
  downloadBlob(recordingFileName(recording), new Blob([serializeRecording(recording)], { type: "application/json" }), doc);
}

/** Refuses an oversized file before reading it into memory. */
export async function readRecordingFile(file: Pick<File, "size" | "text">): Promise<TraceRecording> {
  if (file.size > MAX_RECORDING_BYTES) throw new RecordingError("This recording is larger than 64 MiB.");
  return parseRecording(await file.text());
}

/**
 * Load `recording` into the editor and the trace. Returns `false` (and changes nothing)
 * when the user declines to end the running trace or to replace their own code.
 */
export function importRecording(recording: TraceRecording, confirmReplace: (message: string) => boolean): boolean {
  const [source, ...others] = recording.sources;
  if (source === undefined || others.length > 0) {
    throw new RecordingError(`This recording has ${String(recording.sources.length)} source files; this TraceLab opens single-file recordings only.`);
  }
  // Loading a recording drops the live connection.
  if (selectIsLive(traceStore.getState()) && !confirmReplace(REPLACE_RUN_MESSAGE)) return false;
  const workspace = workspaceStore.getState();
  const editorPreset = workspace.presetId === null ? undefined : findPreset(workspace.presetId);
  const untouchedPreset = editorPreset?.code === workspace.code;
  if (workspace.code !== source.code && !untouchedPreset && !confirmReplace(REPLACE_CODE_MESSAGE)) return false;

  // The preset is restored only when the recorded source is still that preset's code.
  const recordedPreset = recording.preset_id === null ? undefined : findPreset(recording.preset_id);
  workspace.replaceWorkspace({
    code: source.code,
    stdin: recording.stdin ?? "",
    presetId: recordedPreset?.code === source.code ? recordedPreset.id : null,
    sourceName: source.name,
  });
  // A rerun repeats the recorded window.
  workspace.setWindow(recording.window);
  traceStore.getState().load(recording);
  return true;
}
