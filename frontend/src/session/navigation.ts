/**
 * Time-travel navigation over a recorded trace.
 *
 * The backend records every user-visible stop (`trace_mode: "into"` by default), so the
 * debugger verbs are answered from the recording: "step over" skips frames that are
 * deeper in the call stack than the current one, "step out" runs until the current
 * function has returned. Positions past the last received frame clamp to it.
 *
 * Breakpoints are answered from the recording too. A stop *arrives* at its line when it is
 * the first stop, enters a new activation (deeper, or another function at the same depth),
 * or moves its activation to another line; a callee returning mid-line to its call site is
 * not an arrival. Continue, reverse continue and run-to only ever land on arrivals.
 */
import type { CompletedEvent, ExecutionSnapshot } from "../api/contracts";

type Frames = readonly Pick<ExecutionSnapshot, "call_stack">[];

export type LocatedFrame = Pick<ExecutionSnapshot, "call_stack" | "line" | "source_file">;
export type FrameMatcher = (frame: LocatedFrame) => boolean;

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

/** Per stop: whether it arrives at its line (see the module comment). */
export function arrivalFlags(frames: readonly LocatedFrame[]): boolean[] {
  const lastLine: number[] = [];
  const lastFunc: (string | undefined)[] = [];
  let previousDepth = 0;
  return frames.map((frame, i) => {
    const depth = frame.call_stack.length;
    const func = frame.call_stack[depth - 1];
    const newActivation = i === 0 || depth > previousDepth || lastFunc[depth] !== func;
    const arrival = newActivation || lastLine[depth] !== frame.line;
    lastLine[depth] = frame.line;
    lastFunc[depth] = func;
    lastLine.length = depth + 1;
    lastFunc.length = depth + 1;
    previousDepth = depth;
    return arrival;
  });
}

/** Indices of the stops that arrive at a matching location. */
export function breakpointHits(frames: readonly LocatedFrame[], matches: FrameMatcher): number[] {
  const arrivals = arrivalFlags(frames);
  const hits: number[] = [];
  frames.forEach((frame, i) => {
    if (arrivals[i] === true && matches(frame)) hits.push(i);
  });
  return hits;
}

/** The next hit after `current`; with none left, the last frame (the program runs to completion). */
export function continueIndex(frames: readonly LocatedFrame[], current: number, matches: FrameMatcher): number {
  return runToIndex(frames, current, matches) ?? clampIndex(frames.length - 1, frames.length);
}

/** The previous hit before `current`; with none, the first frame. */
export function reverseContinueIndex(frames: readonly LocatedFrame[], current: number, matches: FrameMatcher): number {
  const earlier = breakpointHits(frames, matches).filter((i) => i < current);
  return earlier.at(-1) ?? 0;
}

/** The next arrival at a matching location after `current`, or `null` when there is none. */
export function runToIndex(frames: readonly LocatedFrame[], current: number, matches: FrameMatcher): number | null {
  return breakpointHits(frames, matches).find((i) => i > current) ?? null;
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
