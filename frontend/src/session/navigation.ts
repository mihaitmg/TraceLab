/**
 * Time-travel navigation over a recorded trace.
 *
 * The backend records every user-visible stop (`trace_mode: "into"` by default), so the
 * debugger verbs are answered from the recording: "step over" skips frames that are
 * deeper in the call stack than the current one, "step out" runs until the current
 * function has returned. Positions past the last received frame clamp to it.
 */
import type { CompletedEvent, ExecutionSnapshot } from "../api/contracts";

type Frames = readonly Pick<ExecutionSnapshot, "call_stack">[];

export function clampIndex(index: number, length: number): number {
  if (length === 0) return 0;
  return Math.max(0, Math.min(length - 1, index));
}

function depthAt(frames: Frames, index: number): number {
  return frames[index]?.call_stack.length ?? 0;
}

function nextWhere(frames: Frames, from: number, accept: (depth: number) => boolean): number {
  for (let j = from + 1; j < frames.length; j++) {
    if (accept(depthAt(frames, j))) return j;
  }
  return clampIndex(frames.length - 1, frames.length);
}

export function stepIntoIndex(frames: Frames, current: number): number {
  return clampIndex(current + 1, frames.length);
}

export function stepOverIndex(frames: Frames, current: number): number {
  const depth = depthAt(frames, current);
  return nextWhere(frames, current, (d) => d <= depth);
}

export function stepOutIndex(frames: Frames, current: number): number {
  const depth = depthAt(frames, current);
  return nextWhere(frames, current, (d) => d < depth);
}

export function stepBackIndex(frames: Frames, current: number): number {
  return clampIndex(current - 1, frames.length);
}

/** Program output produced up to and including `index` (plus the exit flush at the end). */
export function stdoutUpTo(
  frames: readonly Pick<ExecutionSnapshot, "stdout_delta">[],
  index: number,
  completion: Pick<CompletedEvent, "stdout_delta"> | null,
): string {
  if (frames.length === 0) return "";
  const last = clampIndex(index, frames.length);
  let out = "";
  for (let i = 0; i <= last; i++) {
    const delta = frames[i]?.stdout_delta;
    if (delta) out += delta;
  }
  if (completion?.stdout_delta && last === frames.length - 1) out += completion.stdout_delta;
  return out;
}
