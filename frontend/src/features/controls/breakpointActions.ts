/**
 * Breakpoint verbs over the recorded trace, backed by the session stores: continue,
 * reverse continue, run to the editor caret and toggling a breakpoint at the caret.
 */
import { useMemo } from "react";
import { type SourceLocation, singleSourceMapper } from "../../session/sourceFiles";
import { matchLocations } from "../../session/breakpoints";
import { editorStore } from "../../session/editorStore";
import { breakpointHits, type FrameMatcher, type LocatedFrame, runToIndex } from "../../session/navigation";
import { traceStore, useTrace } from "../../session/traceStore";
import { useWorkspace, workspaceStore } from "../../session/workspaceStore";

function matcherFor(locations: readonly SourceLocation[], sourceName: string): FrameMatcher {
  return matchLocations(locations, singleSourceMapper(sourceName));
}

/** Matches stops at any breakpoint of the workspace. */
export function currentMatcher(): FrameMatcher {
  const { breakpoints, sourceName } = workspaceStore.getState();
  return matcherFor(breakpoints, sourceName);
}

export function continueToNextBreakpoint(): void {
  traceStore.getState().continueToBreakpoint(currentMatcher());
}

export function reverseContinueToBreakpoint(): void {
  traceStore.getState().reverseContinue(currentMatcher());
}

/** Moves to the next arrival at the caret line; `false` when there is none (or no caret). */
export function runToCursor(): boolean {
  const cursor = editorStore.getState().cursor;
  if (!cursor) return false;
  return traceStore.getState().runTo(matcherFor([cursor], workspaceStore.getState().sourceName));
}

export function toggleBreakpointAtCursor(): void {
  const cursor = editorStore.getState().cursor;
  if (cursor) workspaceStore.getState().toggleBreakpoint(cursor);
}

export function runToCursorState(
  frames: readonly LocatedFrame[],
  current: number,
  cursor: SourceLocation | null,
  sourceName: string,
): { enabled: boolean; title: string } {
  if (!cursor) return { enabled: false, title: "Place the cursor on a line in the editor" };
  if (frames.length === 0) return { enabled: false, title: "Run the program to record a trace first" };
  const target = runToIndex(frames, current, matcherFor([cursor], sourceName));
  return target === null ? { enabled: false, title: `Line ${cursor.line} is not reached after this step` } : { enabled: true, title: `Run to line ${cursor.line}` };
}

const NO_HITS: readonly number[] = [];

/** The last hits worked out, shared by every view of the same recording and breakpoints. */
let lastHits: { frames: readonly LocatedFrame[]; breakpoints: readonly SourceLocation[]; sourceName: string; hits: readonly number[] } | null = null;

function sharedHits(frames: readonly LocatedFrame[], breakpoints: readonly SourceLocation[], sourceName: string): readonly number[] {
  if (breakpoints.length === 0) return NO_HITS;
  if (lastHits?.frames === frames && lastHits.breakpoints === breakpoints && lastHits.sourceName === sourceName) return lastHits.hits;
  const hits = breakpointHits(frames, matcherFor(breakpoints, sourceName));
  lastHits = { frames, breakpoints, sourceName, hits };
  return hits;
}

/** Indices of the recorded stops that arrive at a breakpoint, for the chip and the timeline. */
export function useBreakpointHits(): readonly number[] {
  const frames = useTrace((s) => s.frames);
  const breakpoints = useWorkspace((s) => s.breakpoints);
  const sourceName = useWorkspace((s) => s.sourceName);
  return useMemo(() => sharedHits(frames, breakpoints, sourceName), [frames, breakpoints, sourceName]);
}
