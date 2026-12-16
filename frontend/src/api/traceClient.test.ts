import { beforeEach, describe, expect, it, vi } from "vitest";
import { completed, snapshot } from "../test/builders";
import { createFakeSocket, FakeSocket } from "../test/fakeSocket";
import type { TraceEventMessage } from "./contracts";
import { backoffDelay, CONNECTION_LOST, openTrace, SERVER_BUSY, SERVER_UNREACHABLE, type TraceClientOptions } from "./traceClient";

const REQUEST = { action: "start" as const, code: "int main(void){return 0;}", stdin: null, trace_mode: "into" as const };

function harness(options: Partial<TraceClientOptions> = {}) {
  const events: TraceEventMessage[] = [];
  const retries: number[] = [];
  const timers: { fn: () => void; ms: number }[] = [];
  const onOpen = vi.fn();
  const connection = openTrace(
    REQUEST,
    { onOpen, onEvent: (e) => events.push(e), onRetry: (n) => retries.push(n.delayMs) },
    {
      url: "ws://test/ws/trace",
      createSocket: createFakeSocket,
      setTimer: (fn, ms) => {
        timers.push({ fn, ms });
        return timers.length;
      },
      clearTimer: () => undefined,
      ...options,
    },
  );
  const runTimers = () => {
    while (timers.length > 0) timers.shift()?.fn();
  };
  return { connection, events, retries, timers, runTimers, onOpen };
}

beforeEach(() => {
  FakeSocket.reset();
});

describe("TraceConnection", () => {
  it("sends the start request on open and forwards events in order", () => {
    const h = harness();
    const socket = FakeSocket.last();
    socket.open();
    expect(h.onOpen).toHaveBeenCalledOnce();
    expect(JSON.parse(socket.sent[0]!)).toEqual(REQUEST);

    socket.emit(snapshot(0));
    socket.emit(snapshot(1));
    socket.emit(completed(2));
    socket.serverClose(1000);

    expect(h.events.map((e) => e.event)).toEqual(["snapshot", "snapshot", "completed"]);
    expect(h.connection.isActive).toBe(false);
  });

  it("retries with backoff while the server is busy, before any snapshot", () => {
    const h = harness({ baseBackoffMs: 100 });
    const first = FakeSocket.last();
    first.open();
    first.emit({ event: "error", error_type: "ServerBusy", detail: "full" });
    first.serverClose(1013);
    expect(h.events).toEqual([]);
    expect(h.retries).toEqual([100]);

    h.runTimers();
    const second = FakeSocket.last();
    expect(second).not.toBe(first);
    second.open();
    second.emit(snapshot(0));
    second.emit(completed(1));
    expect(h.events.map((e) => e.event)).toEqual(["snapshot", "completed"]);
    expect(h.onOpen).toHaveBeenCalledTimes(2);
  });

  it("reports ServerBusy once the attempts are exhausted", () => {
    const h = harness({ maxAttempts: 1 });
    const socket = FakeSocket.last();
    socket.open();
    socket.emit({ event: "error", error_type: "ServerBusy", detail: "full" });
    expect(h.events).toEqual([{ event: "error", error_type: "ServerBusy", detail: "full" }]);
  });

  it("gives up with ServerUnreachable when the socket never opens", () => {
    const h = harness({ maxAttempts: 3, baseBackoffMs: 50 });
    FakeSocket.last().serverClose(1006);
    h.runTimers();
    FakeSocket.last().serverClose(1006);
    h.runTimers();
    FakeSocket.last().serverClose(1006);
    expect(FakeSocket.instances).toHaveLength(3);
    expect(h.retries).toEqual([50, 100]);
    expect(h.events).toHaveLength(1);
    expect(h.events[0]).toMatchObject({ event: "error", error_type: SERVER_UNREACHABLE });
  });

  it("synthesizes ConnectionLost when an open stream drops without a terminal event", () => {
    const h = harness();
    const socket = FakeSocket.last();
    socket.open();
    socket.emit(snapshot(0));
    socket.serverClose(1006);
    expect(h.events.map((e) => e.event)).toEqual(["snapshot", "error"]);
    expect(h.events[1]).toMatchObject({ error_type: CONNECTION_LOST });
    expect(FakeSocket.instances).toHaveLength(1);
  });

  it("does not retry ServerBusy once snapshots were delivered", () => {
    const h = harness();
    const socket = FakeSocket.last();
    socket.open();
    socket.emit(snapshot(0));
    socket.emit({ event: "error", error_type: "ServerBusy", detail: "late" });
    expect(h.events.map((e) => e.event)).toEqual(["snapshot", "error"]);
  });

  it("stops at the first snapshot of another schema version with a SchemaMismatch error", () => {
    const h = harness();
    const socket = FakeSocket.last();
    socket.open();
    socket.emit({ ...snapshot(0), schema_version: 3 });
    socket.emit(snapshot(1));
    expect(h.events).toEqual([
      {
        event: "error",
        error_type: "SchemaMismatch",
        detail: "Backend wire schema v3 does not match frontend v6 — restart the backend server",
      },
    ]);
    expect(socket.closedWith).toBe(1000);
    expect(h.connection.isActive).toBe(false);
  });

  it("turns an unreadable frame into a ProtocolError and closes the socket", () => {
    const h = harness();
    const socket = FakeSocket.last();
    socket.open();
    socket.emit("{oops");
    expect(h.events).toEqual([expect.objectContaining({ event: "error", error_type: "ProtocolError" })]);
    expect(socket.closedWith).toBe(1000);
  });

  it("goes silent after cancel and closes the socket", () => {
    const h = harness();
    const socket = FakeSocket.last();
    socket.open();
    socket.emit(snapshot(0));
    h.connection.cancel();
    expect(socket.closedWith).toBe(1000);
    socket.emit(snapshot(1));
    socket.serverClose(1000);
    expect(h.events).toHaveLength(1);
    h.connection.cancel();
  });

  it("cancelling during a backoff wait never opens another socket", () => {
    const h = harness();
    FakeSocket.last().serverClose(1006);
    expect(h.timers).toHaveLength(1);
    h.connection.cancel();
    h.runTimers();
    expect(FakeSocket.instances).toHaveLength(1);
    expect(h.events).toEqual([]);
  });
});

describe("TraceConnection terminal and retry lifecycle", () => {
  it("closes its socket once the server sends a terminal event", () => {
    const h = harness();
    const socket = FakeSocket.last();
    socket.open();
    socket.emit(completed(0));
    expect(socket.closedWith).toBe(1000);
    expect(h.connection.isActive).toBe(false);
  });

  it("delivers exactly one terminal event even when the caller throws on it", () => {
    const events: TraceEventMessage[] = [];
    openTrace(REQUEST, {
      onEvent: (e) => {
        events.push(e);
        if (e.event !== "snapshot") throw new Error("view crashed");
      },
    }, { url: "ws://test/ws/trace", createSocket: createFakeSocket });
    const socket = FakeSocket.last();
    socket.open();
    expect(() => {
      socket.emit(completed(0));
    }).toThrow("view crashed");
    socket.serverClose(1006);
    expect(events.map((e) => e.event)).toEqual(["completed"]);
  });

  it("a cancel from onRetry clears the retry timer it would have armed", () => {
    const armed: unknown[] = [];
    const cleared: unknown[] = [];
    const holder: { connection: ReturnType<typeof openTrace> | null } = { connection: null };
    holder.connection = openTrace(REQUEST, {
      onEvent: () => undefined,
      onRetry: () => holder.connection?.cancel(),
    }, {
      url: "ws://test/ws/trace",
      createSocket: createFakeSocket,
      setTimer: () => {
        armed.push(armed.length + 1);
        return armed.length;
      },
      clearTimer: (handle) => cleared.push(handle),
    });
    FakeSocket.last().serverClose(1006);
    expect(armed).toEqual([1]);
    expect(cleared).toEqual([1]);
  });

  it("retries when the start request cannot be sent, without reporting the socket open", () => {
    const h = harness({
      createSocket: (url) => {
        const socket = new FakeSocket(url);
        if (FakeSocket.instances.length === 1) {
          socket.send = () => {
            throw new Error("InvalidStateError");
          };
        }
        return socket as unknown as WebSocket;
      },
      baseBackoffMs: 100,
    });
    const first = FakeSocket.last();
    first.open();
    expect(h.onOpen).not.toHaveBeenCalled();
    expect(h.retries).toEqual([100]);
    expect(first.closedWith).toBe(1000);
    h.runTimers();
    const second = FakeSocket.last();
    second.open();
    expect(second.sent).toHaveLength(1);
    expect(h.onOpen).toHaveBeenCalledTimes(1);
  });

  it("gives up with ServerUnreachable when the start request never goes out", () => {
    const h = harness({
      maxAttempts: 1,
      createSocket: (url) => {
        const socket = new FakeSocket(url);
        socket.send = () => {
          throw new Error("InvalidStateError");
        };
        return socket as unknown as WebSocket;
      },
    });
    FakeSocket.last().open();
    expect(h.events).toHaveLength(1);
    expect(h.events[0]).toMatchObject({ event: "error", error_type: SERVER_UNREACHABLE });
  });

  it("retries a bare 1013 close before any snapshot", () => {
    const h = harness({ baseBackoffMs: 100 });
    const first = FakeSocket.last();
    first.open();
    first.serverClose(1013);
    expect(h.events).toEqual([]);
    expect(h.retries).toEqual([100]);
    h.runTimers();
    expect(FakeSocket.instances).toHaveLength(2);
  });

  it("schedules one retry for a ServerBusy frame followed by its 1013 close", () => {
    const h = harness({ baseBackoffMs: 100 });
    const socket = FakeSocket.last();
    socket.open();
    socket.emit({ event: "error", error_type: SERVER_BUSY, detail: "full" });
    socket.serverClose(1013);
    expect(h.retries).toEqual([100]);
    expect(h.timers).toHaveLength(1);
  });

  it("reports ServerBusy for a bare 1013 close once the attempts are exhausted", () => {
    const h = harness({ maxAttempts: 1 });
    const socket = FakeSocket.last();
    socket.open();
    socket.serverClose(1013, "at capacity");
    expect(h.retries).toEqual([]);
    expect(h.events).toHaveLength(1);
    expect(h.events[0]).toMatchObject({ event: "error", error_type: SERVER_BUSY });
  });

  it("does not retry a bare 1013 close once snapshots were delivered", () => {
    const h = harness();
    const socket = FakeSocket.last();
    socket.open();
    socket.emit(snapshot(0));
    socket.serverClose(1013);
    expect(h.retries).toEqual([]);
    expect(h.events[1]).toMatchObject({ event: "error", error_type: CONNECTION_LOST });
  });
});

describe("backoffDelay", () => {
  it("doubles per attempt up to the cap", () => {
    expect([1, 2, 3, 4, 5].map((a) => backoffDelay(a, 400, 4000))).toEqual([400, 800, 1600, 3200, 4000]);
  });
});
