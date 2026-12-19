/**
 * Recording windows, as the controls and indicators word them. A bound is the `hit`-th
 * GDB breakpoint hit on a line since the program started (a `for` or `while` header is
 * hit once, on entering the loop); the backend reports the line it resolved a bound to.
 */
import {
  type CompletedEvent,
  type ExecutionSnapshot,
  MAX_WINDOW_HIT,
  type RecordingWindow,
  type TerminalEvent,
  type WindowBound,
} from "../../api/contracts";

export function ordinal(n: number): string {
  const tens = n % 100;
  if (tens >= 11 && tens <= 13) return `${String(n)}th`;
  const suffix = ["th", "st", "nd", "rd"][n % 10] ?? "th";
  return `${String(n)}${suffix}`;
}

function bound(b: WindowBound): string {
  return `line ${String(b.line)} (${ordinal(b.hit ?? 1)} hit)`;
}

/** One sentence for the control's tooltip: `Records from line 42 (3rd hit)`. */
export function describeWindow(w: RecordingWindow | null): string {
  const start = w?.start ?? null;
  const stop = w?.stop ?? null;
  if (start && stop) return `Records from ${bound(start)} to ${bound(stop)}`;
  if (start) return `Records from ${bound(start)}`;
  if (stop) return `Records until ${bound(stop)}`;
  return "Records the whole run";
}

/** The control's button text: `Window: L42 → L80`. */
export function windowLabel(w: RecordingWindow | null): string {
  const start = w?.start ?? null;
  const stop = w?.stop ?? null;
  if (!start && !stop) return "Window";
  const from = start ? `L${String(start.line)}` : "start";
  const to = stop ? `L${String(stop.line)}` : "end";
  return `Window: ${from} → ${to}`;
}

/** Whether the recording skipped the run before its first step, and after its last. */
export function windowEdges(
  frames: readonly Pick<ExecutionSnapshot, "window">[],
  completion: CompletedEvent | null,
): { fastForwardedBefore: boolean; fastForwardedAfter: boolean } {
  const opening =
    (frames[0] as { window?: ExecutionSnapshot["window"] } | undefined)
      ?.window ?? null;
  const outcome =
    (completion as { window?: CompletedEvent["window"] } | null)?.window ??
    null;
  return {
    fastForwardedBefore: opening !== null,
    fastForwardedAfter: outcome?.tail_fast_forwarded === true,
  };
}

/** The notice of a window whose start the program never reached, or null. */
export function neverReachedNotice(
  terminal: TerminalEvent | null,
  window: RecordingWindow | null | undefined,
): string | null {
  if (terminal?.event !== "completed") return null;
  const outcome =
    (terminal as { window?: CompletedEvent["window"] }).window ?? null;
  const start = window?.start ?? null;
  if (outcome === null || outcome.start_reached || start === null) return null;
  const ending = terminal.signal
    ? `the program was killed by ${terminal.signal}`
    : terminal.exit_code === null
      ? "the program ended"
      : `the program exited with code ${String(terminal.exit_code)}`;
  return `The window's start (line ${String(start.line)}, hit ${String(start.hit ?? 1)}) was never reached; ${ending}.`;
}

/** A window from the popover's fields, or a reason it cannot be one. */
export function parseWindowFields(
  fields: {
    startLine: string;
    startHit: string;
    stopLine: string;
    stopHit: string;
  },
  lineCount: number,
): RecordingWindow | null | string {
  const read = (
    lineText: string,
    hitText: string,
    name: string,
  ): WindowBound | null | string => {
    if (lineText.trim() === "")
      return hitText.trim() === "" ? null : `The ${name} hit needs a ${name} line.`;
    const line = Number(lineText);
    const hit = hitText.trim() === "" ? 1 : Number(hitText);
    if (!Number.isInteger(line) || line < 1 || line > lineCount)
      return `The ${name} line must be between 1 and ${String(lineCount)}.`;
    if (!Number.isInteger(hit) || hit < 1 || hit > MAX_WINDOW_HIT)
      return `The ${name} hit must be between 1 and 1,000,000.`;
    return { line, hit };
  };
  const start = read(fields.startLine, fields.startHit, "start");
  if (typeof start === "string") return start;
  const stop = read(fields.stopLine, fields.stopHit, "stop");
  if (typeof stop === "string") return stop;
  return start || stop ? { start, stop } : null;
}
