/**
 * Why a run (or an import) did not produce a full trace, as the failure banner shows it.
 * Mapped from the terminal wire event of a live run, or from a refused recording file.
 */
import { SCHEMA_MISMATCH, type TraceEventMessage } from "../api/contracts";
import { CONNECTION_LOST, SERVER_BUSY, SERVER_UNREACHABLE } from "../api/traceClient";

export interface RunFailure {
  /**
   * `schema`: the backend speaks another wire version; nothing of the run was rendered.
   * `import`: a recording file was refused; the loaded trace is untouched.
   */
  kind: "compile" | "runtime" | "connection" | "schema" | "import";
  errorType: string;
  title: string;
  detail: string;
}

const CONNECTION_ERRORS = new Set([SERVER_UNREACHABLE, CONNECTION_LOST, SERVER_BUSY, "ProtocolError"]);
const SCHEMA_MISMATCH_DETAIL =
  "Nothing from this run was rendered: snapshots of another wire version would be misread. " +
  "After the restart (or reload), press Retry.";

function humanize(errorType: string): string {
  return errorType
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/_/g, " ")
    .replace(/^./, (c) => c.toUpperCase());
}

export function failureFromEvent(event: TraceEventMessage): RunFailure | null {
  if (event.event === "compile_error") {
    return {
      kind: "compile",
      errorType: "CompileError",
      title: "Compilation failed",
      detail: event.stderr.trim() || "The compiler reported an error without output.",
    };
  }
  if (event.event === "error" && event.error_type === SCHEMA_MISMATCH) {
    return { kind: "schema", errorType: event.error_type, title: event.detail, detail: SCHEMA_MISMATCH_DETAIL };
  }
  if (event.event === "error") {
    return {
      kind: CONNECTION_ERRORS.has(event.error_type) ? "connection" : "runtime",
      errorType: event.error_type,
      title: humanize(event.error_type),
      detail: event.detail,
    };
  }
  return null;
}

export function importFailure(detail: string): RunFailure {
  return { kind: "import", errorType: "RecordingError", title: "Could not import the recording", detail };
}
