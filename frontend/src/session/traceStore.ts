/**
 * Trace session state: one run at a time, its recorded frames, the replay cursor and
 * auto-play. The WebSocket connection lives in the store closure, never in React state,
 * so starting a run, cancelling it, or unmounting a view can never leak a socket.
 *
 * A trace is either recorded live or loaded from a recording file (`origin`); both replay
 * the same way, and loading one supersedes a live run exactly like starting a new run.
 */
import { createStore, useStore } from "zustand";
import { type CompletedEvent, type ExecutionSnapshot, type TerminalEvent, type TraceMode, type TraceStartRequest } from "../api/contracts";
import type { TraceRecording } from "../api/recording";
import { openTrace, type RetryNotice, type TraceCallbacks, type TraceConnection } from "../api/traceClient";
import { type FrameRef, inspectedDepth, retainSelection } from "./frames";
import {
  clampIndex,
  continueIndex,
  type FrameMatcher,
  reverseContinueIndex,
  runToIndex,
  stepBackIndex,
  stepIntoIndex,
  stepOutIndex,
  stepOverIndex,
} from "./navigation";
import { failureFromEvent, importFailure, type RunFailure } from "./runFailure";
import { workspaceStore } from "./workspaceStore";

export { failureFromEvent, type RunFailure } from "./runFailure";

export type RunStatus = "idle" | "connecting" | "streaming" | "completed" | "failed" | "cancelled";

export interface TraceState {
  status: RunStatus;
  runId: number;
  frames: ExecutionSnapshot[];
  cursor: number;
  completion: CompletedEvent | null;
  /** The event that ended the run (kept so the recording can be exported verbatim). */
  terminal: TerminalEvent | null;
  failure: RunFailure | null;
  retry: RetryNotice | null;
  lastRequest: TraceStartRequest | null;
  traceMode: TraceMode;
  playing: boolean;
  speedMs: number;
  /** A caller frame picked in the call stack panel; `null` follows the leaf frame. */
  selectedFrame: FrameRef | null;
  /** Recorded by a run of this tab, or loaded from a recording file. */
  origin: "live" | "import";
}

export interface TraceActions {
  run: (code: string, stdin: string) => void;
  rerun: () => void;
  cancel: () => void;
  reset: () => void;
  seek: (index: number) => void;
  stepInto: () => void;
  stepOver: () => void;
  stepOut: () => void;
  stepBack: () => void;
  /** Jump to the next stop that arrives at a breakpoint, or to the end of the recording. */
  continueToBreakpoint: (matches: FrameMatcher) => void;
  /** Jump to the previous stop that arrived at a breakpoint, or to the first stop. */
  reverseContinue: (matches: FrameMatcher) => void;
  /** Jump to the next arrival at a location; `false` (and no move) when there is none. */
  runTo: (matches: FrameMatcher) => boolean;
  play: () => void;
  pause: () => void;
  togglePlay: () => void;
  setSpeed: (ms: number) => void;
  setTraceMode: (mode: TraceMode) => void;
  dismissFailure: () => void;
  /** Inspect the frame at `depth` of the current stop (`null` or the leaf: follow the leaf). */
  selectFrame: (depth: number | null) => void;
  /** Replace the trace with a parsed recording; any live run is dropped. */
  load: (recording: TraceRecording) => void;
  /** Show why a recording file was refused; the loaded trace stays as it is. */
  reportImportFailure: (detail: string) => void;
}

export type TraceStore = TraceState & TraceActions;

export const MIN_SPEED_MS = 40;
export const MAX_SPEED_MS = 1500;
export const DEFAULT_SPEED_MS = 350;
/** Incoming snapshots are appended in batches so a 2,000-step trace renders smoothly. */
export const FLUSH_INTERVAL_MS = 40;

export interface TraceStoreDeps {
  open: (request: TraceStartRequest, callbacks: TraceCallbacks) => TraceConnection;
  setTimer: (fn: () => void, ms: number) => unknown;
  clearTimer: (handle: unknown) => void;
  setRepeating: (fn: () => void, ms: number) => unknown;
  clearRepeating: (handle: unknown) => void;
}

const browserDeps: TraceStoreDeps = {
  open: (request, callbacks) => openTrace(request, callbacks),
  setTimer: (fn, ms) => window.setTimeout(fn, ms),
  clearTimer: (handle) => { window.clearTimeout(handle as number); },
  setRepeating: (fn, ms) => window.setInterval(fn, ms),
  clearRepeating: (handle) => { window.clearInterval(handle as number); },
};

const initialState = (): TraceState => ({
  status: "idle",
  runId: 0,
  frames: [],
  cursor: 0,
  completion: null,
  terminal: null,
  failure: null,
  retry: null,
  lastRequest: null,
  traceMode: "into",
  playing: false,
  speedMs: DEFAULT_SPEED_MS,
  selectedFrame: null,
  origin: "live",
});

export function createTraceStore(deps: TraceStoreDeps = browserDeps) {
  let connection: TraceConnection | null = null;
  let pending: ExecutionSnapshot[] = [];
  let flushTimer: unknown = null;
  let playTimer: unknown = null;

  return createStore<TraceStore>()((set, get) => {
    const stopPlayTimer = () => {
      if (playTimer !== null) {
        deps.clearRepeating(playTimer);
        playTimer = null;
      }
    };

    const flush = () => {
      if (flushTimer !== null) {
        deps.clearTimer(flushTimer);
        flushTimer = null;
      }
      if (pending.length === 0) return;
      const batch = pending;
      pending = [];
      set((s) => ({ frames: s.frames.concat(batch) }));
    };

    const dropConnection = () => {
      connection?.cancel();
      connection = null;
      pending = [];
      if (flushTimer !== null) {
        deps.clearTimer(flushTimer);
        flushTimer = null;
      }
    };

    /** Move the cursor; a picked caller stays selected only while it is still a caller. */
    const moveTo = (cursor: number, extra: Partial<TraceState> = {}) => {
      const frame = get().frames[cursor] ?? null;
      set({ ...extra, cursor, selectedFrame: retainSelection(get().selectedFrame, frame) });
    };

    const tick = () => {
      const { cursor, frames, status } = get();
      if (cursor < frames.length - 1) {
        moveTo(cursor + 1);
      } else if (status !== "connecting" && status !== "streaming") {
        stopPlayTimer();
        set({ playing: false });
      }
    };

    const startPlayTimer = () => {
      stopPlayTimer();
      playTimer = deps.setRepeating(tick, get().speedMs);
    };

    const navigate = (next: (frames: ExecutionSnapshot[], cursor: number) => number) => {
      flush();
      stopPlayTimer();
      const { frames, cursor } = get();
      moveTo(next(frames, cursor), { playing: false });
    };

    const start = (request: TraceStartRequest) => {
      dropConnection();
      stopPlayTimer();
      const runId = get().runId + 1;
      set({
        ...initialState(),
        runId,
        status: "connecting",
        lastRequest: request,
        traceMode: get().traceMode,
        speedMs: get().speedMs,
      });

      const isCurrent = () => get().runId === runId;
      connection = deps.open(request, {
        onOpen: () => {
          if (isCurrent()) set({ status: "streaming", retry: null });
        },
        onRetry: (notice) => {
          if (isCurrent()) set({ status: "connecting", retry: notice });
        },
        onEvent: (event) => {
          if (!isCurrent()) return;
          if (event.event === "snapshot") {
            pending.push(event);
            flushTimer ??= deps.setTimer(flush, FLUSH_INTERVAL_MS);
            return;
          }
          flush();
          connection = null;
          if (event.event === "completed") {
            set({ status: "completed", completion: event, terminal: event, retry: null });
          } else {
            set({ status: "failed", failure: failureFromEvent(event), terminal: event, retry: null });
          }
        },
      });
    };

    return {
      ...initialState(),

      run: (code, stdin) => {
        const { window } = workspaceStore.getState();
        start({
          action: "start",
          code,
          stdin: stdin === "" ? null : stdin,
          trace_mode: get().traceMode,
          ...(window ? { window } : {}),
        });
      },

      rerun: () => {
        const request = get().lastRequest;
        if (request) start({ ...request, trace_mode: get().traceMode });
      },

      cancel: () => {
        const { status } = get();
        if (status !== "connecting" && status !== "streaming") return;
        flush();
        dropConnection();
        stopPlayTimer();
        set({ status: "cancelled", playing: false, retry: null });
      },

      reset: () => {
        dropConnection();
        stopPlayTimer();
        set({ ...initialState(), runId: get().runId + 1, traceMode: get().traceMode, speedMs: get().speedMs });
      },

      seek: (index) => {
        navigate((frames) => clampIndex(Math.round(index), frames.length));
      },
      stepInto: () => {
        navigate(stepIntoIndex);
      },
      stepOver: () => {
        navigate(stepOverIndex);
      },
      stepOut: () => {
        navigate(stepOutIndex);
      },
      stepBack: () => {
        navigate(stepBackIndex);
      },
      continueToBreakpoint: (matches) => {
        navigate((frames, cursor) => continueIndex(frames, cursor, matches));
      },
      reverseContinue: (matches) => {
        navigate((frames, cursor) => reverseContinueIndex(frames, cursor, matches));
      },
      runTo: (matches) => {
        flush();
        const { frames, cursor } = get();
        const target = runToIndex(frames, cursor, matches);
        if (target === null) return false;
        stopPlayTimer();
        moveTo(target, { playing: false });
        return true;
      },

      play: () => {
        flush();
        const { frames, cursor, status } = get();
        if (frames.length === 0) return;
        const live = status === "connecting" || status === "streaming";
        if (cursor >= frames.length - 1 && !live) moveTo(0);
        set({ playing: true });
        startPlayTimer();
      },

      pause: () => {
        stopPlayTimer();
        set({ playing: false });
      },

      togglePlay: () => {
        if (get().playing) get().pause();
        else get().play();
      },

      setSpeed: (ms) => {
        const speedMs = Math.max(MIN_SPEED_MS, Math.min(MAX_SPEED_MS, Math.round(ms)));
        set({ speedMs });
        if (get().playing) startPlayTimer();
      },

      setTraceMode: (traceMode) => {
        set({ traceMode });
      },

      dismissFailure: () => {
        set({ failure: null });
      },

      selectFrame: (depth) => {
        const frame = selectCurrentFrame(get());
        const func = depth === null || !frame ? undefined : frame.call_stack[depth];
        const selection = depth !== null && func !== undefined ? { depth, func } : null;
        set({ selectedFrame: retainSelection(selection, frame) });
      },

      load: (recording) => {
        dropConnection();
        stopPlayTimer();
        const { terminal } = recording;
        const source = recording.sources[0];
        // Bumping runId makes any event of the superseded run stale.
        set({
          ...initialState(),
          runId: get().runId + 1,
          status: recording.status,
          frames: recording.frames,
          completion: terminal?.event === "completed" ? terminal : null,
          terminal,
          failure: terminal ? failureFromEvent(terminal) : null,
          lastRequest: source
            ? { action: "start", code: source.code, stdin: recording.stdin, trace_mode: recording.trace_mode, ...(recording.window ? { window: recording.window } : {}) }
            : null,
          traceMode: recording.trace_mode,
          speedMs: get().speedMs,
          origin: "import",
        });
      },

      reportImportFailure: (detail) => {
        set({ failure: importFailure(detail) });
      },
    };
  });
}

export const traceStore = createTraceStore();

export function useTrace<T>(selector: (state: TraceStore) => T): T {
  return useStore(traceStore, selector);
}

export function selectCurrentFrame(state: TraceState): ExecutionSnapshot | null {
  if (state.frames.length === 0) return null;
  return state.frames[clampIndex(state.cursor, state.frames.length)] ?? null;
}

/**
 * Selector of the frame `offset` steps from the current one (`undefined` past either end).
 * It returns a stored reference, so a subscriber re-renders only when that frame changes,
 * not on every streamed batch.
 */
export function selectFrameNear(offset: number): (state: TraceState) => ExecutionSnapshot | undefined {
  return (state) => (state.frames.length === 0 ? undefined : state.frames[clampIndex(state.cursor, state.frames.length) + offset]);
}

export function selectPreviousFrame(state: TraceState): ExecutionSnapshot | null {
  if (state.frames.length === 0 || state.cursor <= 0) return null;
  return state.frames[clampIndex(state.cursor - 1, state.frames.length)] ?? null;
}

/** Depth (index into `call_stack`) of the frame being inspected at the current stop. */
export function selectInspectedDepth(state: TraceState): number | null {
  const frame = selectCurrentFrame(state);
  return frame ? inspectedDepth(state.selectedFrame, frame) : null;
}

export function selectIsLive(state: TraceState): boolean {
  return state.status === "connecting" || state.status === "streaming";
}
