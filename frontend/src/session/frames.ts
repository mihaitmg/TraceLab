/**
 * Stack frames of one recorded stop, and which one the user is inspecting.
 *
 * The leaf frame is `call_stack.at(-1)` with `stack_frames.locals`; every suspended
 * caller arrives in `stack_frames.callers`. A selection names a caller by depth and
 * function, so it survives stepping inside the same callee and lapses as soon as that
 * caller is the leaf again or has returned.
 *
 * `stack_frames.callers`, `ArraySnapshot.frame_depth` and the frames' `hazards` are newer
 * than the rest of the snapshot: an older recording omits them. They are read only here
 * (`callerFrames`, `arrayDepth`, `scopeAt`), where a missing field means "no caller scope",
 * "owned by the leaf" and "nothing unsafe" instead of a render crash.
 */
import type { ArraySnapshot, CallerFrame, ExecutionSnapshot, LocalHazard, Scalar } from "../api/contracts";

export type Hazards = Readonly<Record<string, LocalHazard | undefined>>;

const NO_HAZARDS: Hazards = {};

export interface FrameRef {
  /** Index into `call_stack` (outermost = 0). */
  depth: number;
  func: string;
}

export interface FrameScope {
  depth: number;
  func: string;
  /** Where the frame is stopped: the current line for the leaf, the call site for a caller. */
  line: number | null;
  locals: Readonly<Record<string, Scalar | undefined>>;
  /** Unsafe locals of the frame (dangling pointers, values read from freed or out-of-bounds memory). */
  hazards: Hazards;
  isLeaf: boolean;
}

export function leafDepth(frame: Pick<ExecutionSnapshot, "call_stack">): number {
  return Math.max(0, frame.call_stack.length - 1);
}

/** Suspended callers of the stop; empty when the snapshot predates the field. */
export function callerFrames(frame: Pick<ExecutionSnapshot, "stack_frames">): readonly CallerFrame[] {
  return (frame.stack_frames as { callers?: readonly CallerFrame[] | null }).callers ?? [];
}

/** The selection, if it still names a suspended caller of `frame`; otherwise `null`. */
export function retainSelection(selection: FrameRef | null, frame: ExecutionSnapshot | null): FrameRef | null {
  if (!selection || !frame) return null;
  const valid = selection.depth < leafDepth(frame) && frame.call_stack[selection.depth] === selection.func;
  return valid ? selection : null;
}

/** Depth of the frame being inspected: the selected caller, or the leaf. */
export function inspectedDepth(selection: FrameRef | null, frame: ExecutionSnapshot): number {
  return retainSelection(selection, frame)?.depth ?? leafDepth(frame);
}

function hazardsOf(scope: { hazards?: Hazards | null } | undefined): Hazards {
  return scope?.hazards ?? NO_HAZARDS;
}

export function scopeAt(frame: ExecutionSnapshot, depth: number): FrameScope | null {
  const leaf = leafDepth(frame);
  const func = frame.call_stack[depth];
  if (depth === leaf) {
    return { depth, func: func ?? "", line: frame.line, locals: frame.stack_frames.locals, hazards: hazardsOf(frame.stack_frames), isLeaf: true };
  }
  if (func === undefined || depth > leaf || depth < 0) return null;
  const caller = callerFrames(frame).find((c) => c.depth === depth && c.function === func);
  return { depth, func, line: caller?.line ?? null, locals: caller?.locals ?? {}, hazards: hazardsOf(caller), isLeaf: false };
}

/** Every frame of the stop, innermost first (the order of the call stack panel). */
export function frameScopes(frame: ExecutionSnapshot): FrameScope[] {
  const scopes: FrameScope[] = [];
  for (let depth = leafDepth(frame); depth >= 0; depth--) {
    const scope = scopeAt(frame, depth);
    if (scope) scopes.push(scope);
  }
  return scopes;
}

/** Locals of the same activation one stop earlier, or `null` when that frame is new. */
export function previousLocals(frame: ExecutionSnapshot, previous: ExecutionSnapshot | null, depth: number): FrameScope["locals"] | null {
  if (!previous || previous.call_stack.length <= depth) return null;
  if (previous.call_stack.slice(0, depth + 1).join("/") !== frame.call_stack.slice(0, depth + 1).join("/")) return null;
  return scopeAt(previous, depth)?.locals ?? null;
}

/**
 * The frame that owns an array (its `frame_depth`), within the stop's call stack. An
 * array without one belongs to the leaf, the only frame older backends reported arrays of.
 */
export function arrayDepth(array: Pick<ArraySnapshot, "frame_depth">, frame: Pick<ExecutionSnapshot, "call_stack">): number {
  const leaf = leafDepth(frame);
  const owner = (array as { frame_depth?: number | null }).frame_depth ?? leaf;
  return Math.min(leaf, Math.max(0, owner));
}
