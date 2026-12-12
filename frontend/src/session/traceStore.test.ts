import { describe, expect, it, vi } from "vitest";
import type { TraceStartRequest } from "../api/contracts";
import type { TraceCallbacks, TraceConnection } from "../api/traceClient";
import { completed, framesWithDepths, snapshot, trail } from "../test/builders";
import { buildRecording, type TraceRecording } from "../api/recording";
import type { FrameMatcher } from "./navigation";
import { importFailure } from "./runFailure";
import { workspaceStore } from "./workspaceStore";
import { createTraceStore, failureFromEvent, FLUSH_INTERVAL_MS, selectCurrentFrame, selectInspectedDepth, type TraceStoreDeps } from "./traceStore";

function setup() {
  const opened: { request: TraceStartRequest; callbacks: TraceCallbacks; cancel: ReturnType<typeof vi.fn> }[] = [];
  const timers = new Map<number, { fn: () => void; ms: number; repeat: boolean }>();
  let nextId = 1;
  const deps: TraceStoreDeps = {
    open: (request, callbacks) => {
      const cancel = vi.fn();
      opened.push({ request, callbacks, cancel });
      return { cancel } as unknown as TraceConnection;
    },
    setTimer: (fn, ms) => {
      timers.set(nextId, { fn, ms, repeat: false });
      return nextId++;
    },
    clearTimer: (h) => timers.delete(h as number),
    setRepeating: (fn, ms) => {
      timers.set(nextId, { fn, ms, repeat: true });
      return nextId++;
    },
    clearRepeating: (h) => timers.delete(h as number),
  };
  const store = createTraceStore(deps);
  const fire = (repeat: boolean, times = 1) => {
    for (let n = 0; n < times; n++) {
      for (const [id, t] of [...timers]) {
        if (t.repeat !== repeat) continue;
        if (!repeat) timers.delete(id);
        t.fn();
      }
    }
  };
  const current = () => {
    const c = opened.at(-1);
    if (!c) throw new Error("no connection");
    return c;
  };
  return { store, opened, timers, current, flushTimers: () => { fire(false); }, tick: (times = 1) => { fire(true, times); } };
}

describe("trace store", () => {
  it("opens a connection with the editor source, stdin and trace mode", () => {
    const { store, current } = setup();
    store.getState().setTraceMode("over");
    store.getState().run("int main(){}", "5\n");
    expect(current().request).toEqual({ action: "start", code: "int main(){}", stdin: "5\n", trace_mode: "over" });
    expect(store.getState().status).toBe("connecting");
    current().callbacks.onOpen?.();
    expect(store.getState().status).toBe("streaming");
  });

  it("sends the workspace's recording window, and a rerun repeats it", () => {
    const { store, current, opened } = setup();
    const window = { start: { line: 12, hit: 5 }, stop: null };
    workspaceStore.getState().setWindow(window);
    try {
      store.getState().run("x", "");
      expect(current().request.window).toEqual(window);
      store.getState().rerun();
      expect(opened).toHaveLength(2);
      expect(current().request.window).toEqual(window);
    } finally {
      workspaceStore.getState().setWindow(null);
    }
    store.getState().run("x", "");
    expect(current().request).not.toHaveProperty("window");
  });

  it("sends a null stdin when the field is empty", () => {
    const { store, current } = setup();
    store.getState().run("x", "");
    expect(current().request.stdin).toBeNull();
  });

  it("batches snapshots and flushes them on a timer or at the terminal event", () => {
    const { store, current, timers, flushTimers } = setup();
    store.getState().run("x", "");
    const cb = current().callbacks;
    cb.onEvent(snapshot(0));
    cb.onEvent(snapshot(1));
    expect(store.getState().frames).toHaveLength(0);
    expect([...timers.values()][0]?.ms).toBe(FLUSH_INTERVAL_MS);
    flushTimers();
    expect(store.getState().frames).toHaveLength(2);
    cb.onEvent(snapshot(2));
    cb.onEvent(completed(3));
    expect(store.getState().frames).toHaveLength(3);
    expect(store.getState().status).toBe("completed");
    expect(store.getState().completion?.total_steps).toBe(3);
  });

  it("keeps recorded frames when the run fails mid-trace", () => {
    const { store, current } = setup();
    store.getState().run("x", "");
    current().callbacks.onEvent(snapshot(0));
    current().callbacks.onEvent({ event: "error", error_type: "StepLimitExceeded", detail: "too many" });
    const state = store.getState();
    expect(state.status).toBe("failed");
    expect(state.frames).toHaveLength(1);
    expect(state.failure).toMatchObject({ kind: "runtime", title: "Step Limit Exceeded" });
  });

  it("maps compile and connection failures", () => {
    expect(failureFromEvent({ event: "compile_error", stderr: "main.c:1: error" })).toMatchObject({ kind: "compile", detail: "main.c:1: error" });
    expect(failureFromEvent({ event: "error", error_type: "ServerUnreachable", detail: "x" })?.kind).toBe("connection");
    expect(failureFromEvent(snapshot(0))).toBeNull();
  });

  it("maps a schema mismatch to a warning whose title is the mismatch itself", () => {
    const message = "Backend wire schema v3 does not match frontend v4 — restart the backend server";
    const failure = failureFromEvent({ event: "error", error_type: "SchemaMismatch", detail: message });
    expect(failure).toMatchObject({ kind: "schema", errorType: "SchemaMismatch", title: message });
    expect(failure?.detail).toMatch(/restart/i);
  });

  it("cancels the previous connection when a new run starts and ignores its late events", () => {
    const { store, opened } = setup();
    store.getState().run("first", "");
    const first = opened[0]!;
    store.getState().run("second", "");
    expect(first.cancel).toHaveBeenCalledOnce();
    first.callbacks.onEvent(snapshot(0));
    first.callbacks.onEvent(completed(1));
    expect(store.getState().status).toBe("connecting");
    expect(store.getState().frames).toHaveLength(0);
  });

  it("stops a live run on cancel and keeps what was recorded", () => {
    const { store, current, flushTimers } = setup();
    store.getState().run("x", "");
    current().callbacks.onEvent(snapshot(0));
    flushTimers();
    store.getState().cancel();
    expect(current().cancel).toHaveBeenCalledOnce();
    expect(store.getState().status).toBe("cancelled");
    expect(store.getState().frames).toHaveLength(1);
  });

  it("re-runs the last request", () => {
    const { store, opened } = setup();
    store.getState().run("code", "in");
    store.getState().rerun();
    expect(opened).toHaveLength(2);
    expect(opened[1]?.request.code).toBe("code");
  });

  it("navigates with debugger verbs and stops auto-play", () => {
    const { store, current } = setup();
    store.getState().run("x", "");
    for (const f of framesWithDepths([1, 2, 2, 1])) current().callbacks.onEvent(f);
    current().callbacks.onEvent(completed(4));
    store.getState().play();
    store.getState().stepOver();
    expect(store.getState().playing).toBe(false);
    expect(store.getState().cursor).toBe(3);
    store.getState().stepBack();
    expect(selectCurrentFrame(store.getState())?.step).toBe(2);
    store.getState().seek(99);
    expect(store.getState().cursor).toBe(3);
  });

  it("auto-plays to the end, then pauses; play from the end restarts", () => {
    const { store, current, tick } = setup();
    store.getState().run("x", "");
    for (const f of framesWithDepths([1, 1, 1])) current().callbacks.onEvent(f);
    current().callbacks.onEvent(completed(3));
    store.getState().play();
    tick(2);
    expect(store.getState().cursor).toBe(2);
    tick();
    expect(store.getState().playing).toBe(false);
    store.getState().play();
    expect(store.getState().cursor).toBe(0);
  });

  it("waits at the newest frame while the trace is still streaming", () => {
    const { store, current, tick, flushTimers } = setup();
    store.getState().run("x", "");
    current().callbacks.onOpen?.();
    current().callbacks.onEvent(snapshot(0));
    flushTimers();
    store.getState().play();
    tick(3);
    expect(store.getState().playing).toBe(true);
    current().callbacks.onEvent(snapshot(1));
    flushTimers();
    tick();
    expect(store.getState().cursor).toBe(1);
  });

  it("keeps a picked caller while stepping inside its callee and follows the leaf once it returns", () => {
    const { store, current, tick } = setup();
    store.getState().run("x", "");
    // main → f1 → f2, back to f1, then a second call of f2 from f1.
    for (const f of framesWithDepths([2, 3, 3, 2, 3])) current().callbacks.onEvent(f);
    current().callbacks.onEvent(completed(5));
    store.getState().seek(1);
    store.getState().selectFrame(1);
    expect(store.getState().selectedFrame).toEqual({ depth: 1, func: "f1" });
    expect(selectInspectedDepth(store.getState())).toBe(1);
    store.getState().stepInto();
    expect(store.getState().selectedFrame).toEqual({ depth: 1, func: "f1" });
    store.getState().stepInto();
    expect(store.getState().selectedFrame).toBeNull();
    expect(selectInspectedDepth(store.getState())).toBe(1);
    // Auto-play applies the same rule: the lapsed pick does not come back.
    store.getState().play();
    tick();
    expect(store.getState().cursor).toBe(4);
    expect(selectInspectedDepth(store.getState())).toBe(2);
  });

  it("ignores picks of the leaf, of frames outside the stack, and without a recording", () => {
    const { store, current } = setup();
    store.getState().selectFrame(0);
    expect(store.getState().selectedFrame).toBeNull();
    expect(selectInspectedDepth(store.getState())).toBeNull();
    store.getState().run("x", "");
    current().callbacks.onEvent(snapshot(0, { call_stack: ["main", "f1"] }));
    current().callbacks.onEvent(completed(1));
    for (const depth of [1, 5, -1, null]) {
      store.getState().selectFrame(depth);
      expect(store.getState().selectedFrame).toBeNull();
    }
    store.getState().selectFrame(0);
    expect(store.getState().selectedFrame).toEqual({ depth: 0, func: "main" });
    store.getState().selectFrame(null);
    expect(store.getState().selectedFrame).toBeNull();
  });

  it("clamps the playback speed", () => {
    const { store } = setup();
    store.getState().setSpeed(1);
    expect(store.getState().speedMs).toBe(40);
    store.getState().setSpeed(99999);
    expect(store.getState().speedMs).toBe(1500);
  });

  it("reset drops the connection and the recording", () => {
    const { store, current } = setup();
    store.getState().run("x", "");
    store.getState().reset();
    expect(current().cancel).toHaveBeenCalled();
    expect(store.getState()).toMatchObject({ status: "idle", frames: [], lastRequest: null });
  });

  describe("breakpoint navigation", () => {
    const onLines =
      (...lines: number[]): FrameMatcher =>
      (f) =>
        lines.includes(f.line);
    const REC = trail([
      ["main", 33],
      ["main>qs", 24],
      ["main>qs", 25],
      ["main>qs>part", 11],
      ["main>qs>part", 20],
      ["main>qs", 25],
      ["main>qs", 26],
      ["main>qs>qs", 24],
      ["main>qs", 27],
    ]);
    const recorded = () => {
      const harness = setup();
      harness.store.getState().run("x", "");
      for (const frame of REC) harness.current().callbacks.onEvent(frame);
      harness.current().callbacks.onEvent(completed(REC.length));
      return harness;
    };

    it("continues to the next breakpoint hit and stops auto-play", () => {
      const { store } = recorded();
      store.getState().play();
      expect(store.getState().playing).toBe(true);
      store.getState().continueToBreakpoint(onLines(24));
      expect(store.getState().cursor).toBe(1);
      expect(store.getState().playing).toBe(false);
    });

    it("reverse-continues to the previous hit", () => {
      const { store } = recorded();
      store.getState().seek(7);
      store.getState().reverseContinue(onLines(24));
      expect(store.getState().cursor).toBe(1);
    });

    it("runs to a location only when it is reached later", () => {
      const { store } = recorded();
      expect(store.getState().runTo(onLines(99))).toBe(false);
      expect(store.getState().cursor).toBe(0);
      expect(store.getState().runTo(onLines(26))).toBe(true);
      expect(store.getState().cursor).toBe(6);
    });

    it("includes frames that are still waiting to be flushed", () => {
      const { store, current } = setup();
      store.getState().run("x", "");
      for (const frame of REC) current().callbacks.onEvent(frame);
      expect(store.getState().frames).toHaveLength(0);
      expect(store.getState().runTo(onLines(26))).toBe(true);
      expect(store.getState().cursor).toBe(6);
    });
  });

  describe("recordings", () => {
    const recording = (overrides: Partial<TraceRecording> = {}): TraceRecording => ({
      ...buildRecording({
        sources: [{ name: "main.c", code: "int main(){}" }],
        stdin: "7\n",
        presetId: null,
        traceMode: "over",
        window: null,
        status: "completed",
        frames: [snapshot(0), snapshot(1), snapshot(2)],
        terminal: completed(3, { signal: "SIGSEGV" }),
        now: new Date("2026-12-06T09:05:03Z"),
      }),
      ...overrides,
    });

    it("loads a recording as the current trace, replayable and re-runnable", () => {
      const { store, current } = setup();
      store.getState().run("old", "");
      current().callbacks.onEvent(snapshot(0));
      store.getState().play();
      const runId = store.getState().runId;
      const rec = recording();
      store.getState().load(rec);
      expect(current().cancel).toHaveBeenCalledOnce();
      expect(store.getState()).toMatchObject({
        frames: rec.frames,
        cursor: 0,
        status: "completed",
        completion: rec.terminal,
        terminal: rec.terminal,
        failure: null,
        origin: "import",
        traceMode: "over",
        lastRequest: { action: "start", code: "int main(){}", stdin: "7\n", trace_mode: "over" },
        playing: false,
        runId: runId + 1,
      });
    });

    it("ignores late events of the run it replaced", () => {
      const { store, current, flushTimers } = setup();
      store.getState().run("old", "");
      const stale = current().callbacks;
      store.getState().load(recording());
      stale.onEvent(snapshot(9));
      stale.onEvent(completed(10));
      flushTimers();
      expect(store.getState()).toMatchObject({ status: "completed", origin: "import" });
      expect(store.getState().frames).toHaveLength(3);
    });

    it("shows the recorded failure of a run that stopped", () => {
      const { store } = setup();
      const terminal = { event: "error" as const, error_type: "StepLimitExceeded", detail: "too many" };
      store.getState().load(recording({ status: "failed", terminal }));
      expect(store.getState()).toMatchObject({ status: "failed", completion: null, terminal });
      expect(store.getState().failure?.kind).toBe("runtime");
    });

    it("reports an import failure without touching the loaded trace", () => {
      const { store, current, flushTimers } = setup();
      store.getState().run("x", "");
      current().callbacks.onEvent(snapshot(0));
      flushTimers();
      current().callbacks.onEvent(completed(1));
      store.getState().reportImportFailure("bad");
      expect(store.getState()).toMatchObject({ status: "completed", failure: importFailure("bad") });
      expect(store.getState().frames).toHaveLength(1);
    });

    it("stores the terminal event of a live run, and a new run is live again", () => {
      const { store, current } = setup();
      store.getState().load(recording());
      store.getState().run("x", "");
      expect(store.getState()).toMatchObject({ origin: "live", terminal: null });
      current().callbacks.onEvent(snapshot(0));
      current().callbacks.onEvent(completed(1));
      expect(store.getState().terminal).toEqual(completed(1));
    });
  });
});
