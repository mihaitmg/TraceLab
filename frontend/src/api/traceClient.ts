/**
 * Typed client for one `/ws/trace` session.
 *
 * Protocol (backend `api/ws_trace.py`): the client sends one `TraceStartRequest`, the
 * server streams `snapshot` events and ends with exactly one terminal event
 * (`completed` / `error` / `compile_error`), then closes. Closing the socket cancels the
 * server-side session, so `cancel()` is the only cleanup a caller ever needs.
 *
 * Guarantees to the caller:
 * - every server event is delivered in order through `onEvent`;
 * - unless `cancel()` was called, exactly one terminal event is delivered, synthesized
 *   locally when the connection fails (`ServerUnreachable`, `ConnectionLost`,
 *   `ProtocolError`), so callers have a single completion path;
 * - after `cancel()` no callback fires again.
 *
 * Reconnects are only attempted while no snapshot has been received yet: when the
 * socket cannot be opened or the start request cannot be sent, or when the server
 * answers `ServerBusy` (its frame, or a bare close code 1013 when the frame was lost).
 * A stream that drops mid-trace cannot resume (its debugger session is gone), so it
 * surfaces as `ConnectionLost` and the caller can start a fresh run.
 */
import {
  type ErrorEvent,
  type TraceEventMessage,
  type TraceStartRequest,
  isTerminalEvent,
  parseTraceEvent,
  ProtocolError,
} from "./contracts";
import { traceSocketUrl } from "./endpoints";

export interface RetryNotice {
  attempt: number;
  maxAttempts: number;
  delayMs: number;
  reason: string;
}

export interface TraceCallbacks {
  /** The socket is open and the start request was sent. */
  onOpen?: () => void;
  onEvent: (event: TraceEventMessage) => void;
  /** A reconnect is scheduled; `onOpen` fires again once it succeeds. */
  onRetry?: (notice: RetryNotice) => void;
}

type SocketFactory = (url: string) => WebSocket;

export interface TraceClientOptions {
  url?: string;
  createSocket?: SocketFactory;
  /** Total connection attempts, including the first one. */
  maxAttempts?: number;
  baseBackoffMs?: number;
  maxBackoffMs?: number;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export const SERVER_BUSY = "ServerBusy";
export const SERVER_UNREACHABLE = "ServerUnreachable";
export const CONNECTION_LOST = "ConnectionLost";

const NORMAL_CLOSURE = 1000;
const TRY_AGAIN_LATER = 1013;
const SOCKET_CONNECTING = 0;
const SOCKET_OPEN = 1;

function localError(errorType: string, detail: string): ErrorEvent {
  return { event: "error", error_type: errorType, detail };
}

export function backoffDelay(attempt: number, baseMs: number, maxMs: number): number {
  return Math.min(maxMs, baseMs * 2 ** Math.max(0, attempt - 1));
}

export class TraceConnection {
  private readonly url: string;
  private readonly createSocket: SocketFactory;
  private readonly maxAttempts: number;
  private readonly baseBackoffMs: number;
  private readonly maxBackoffMs: number;
  private readonly setTimer: (fn: () => void, ms: number) => unknown;
  private readonly clearTimer: (handle: unknown) => void;

  private socket: WebSocket | null = null;
  private retryTimer: unknown = null;
  private attempt = 0;
  private opened = false;
  private snapshots = 0;
  private finished = false;
  private cancelled = false;
  private busyRetryPending = false;

  private readonly request: TraceStartRequest;
  private readonly callbacks: TraceCallbacks;

  constructor(request: TraceStartRequest, callbacks: TraceCallbacks, options: TraceClientOptions = {}) {
    this.request = request;
    this.callbacks = callbacks;
    this.url = options.url ?? traceSocketUrl();
    this.createSocket = options.createSocket ?? ((url) => new WebSocket(url));
    this.maxAttempts = Math.max(1, options.maxAttempts ?? 4);
    this.baseBackoffMs = options.baseBackoffMs ?? 400;
    this.maxBackoffMs = options.maxBackoffMs ?? 4000;
    this.setTimer = options.setTimer ?? ((fn, ms) => window.setTimeout(fn, ms));
    this.clearTimer = options.clearTimer ?? ((handle) => { window.clearTimeout(handle as number); });
  }

  get isActive(): boolean {
    return !this.finished && !this.cancelled;
  }

  start(): this {
    if (this.attempt === 0 && this.isActive) this.connect();
    return this;
  }

  /** Stop the trace: the server tears down GDB when the socket closes. Idempotent. */
  cancel(): void {
    if (this.cancelled) return;
    this.cancelled = true;
    if (this.retryTimer !== null) {
      this.clearTimer(this.retryTimer);
      this.retryTimer = null;
    }
    this.dispose(NORMAL_CLOSURE);
  }

  private connect(): void {
    this.attempt += 1;
    this.opened = false;
    this.busyRetryPending = false;
    let socket: WebSocket;
    try {
      socket = this.createSocket(this.url);
    } catch (err) {
      this.handleConnectFailure(err instanceof Error ? err.message : String(err));
      return;
    }
    this.socket = socket;
    socket.onopen = () => {
      if (!this.isActive || this.socket !== socket) return;
      try {
        socket.send(JSON.stringify(this.request));
      } catch (err) {
        // The server never got the request: a failed connection attempt, not an open one.
        this.dispose(NORMAL_CLOSURE);
        this.handleConnectFailure(`the start request could not be sent (${err instanceof Error ? err.message : String(err)})`);
        return;
      }
      this.opened = true;
      this.callbacks.onOpen?.();
    };
    socket.onmessage = (message: MessageEvent) => {
      if (!this.isActive || this.socket !== socket) return;
      this.handleMessage(message.data);
    };
    socket.onclose = (close: CloseEvent) => {
      if (!this.isActive || this.socket !== socket) return;
      this.socket = null;
      this.handleClose(close);
    };
  }

  private handleMessage(data: unknown): void {
    let event: TraceEventMessage;
    try {
      event = parseTraceEvent(typeof data === "string" ? data : String(data));
    } catch (err) {
      const detail = err instanceof ProtocolError ? err.message : "Unreadable server frame.";
      this.finish(localError(err instanceof ProtocolError ? err.name : "ProtocolError", detail));
      return;
    }
    if (event.event === "snapshot") {
      this.snapshots += 1;
    } else if (
      event.event === "error" &&
      event.error_type === SERVER_BUSY &&
      this.snapshots === 0 &&
      this.attempt < this.maxAttempts
    ) {
      // Retry once the server closes the socket (1013) instead of failing the run.
      this.busyRetryPending = true;
      return;
    }
    if (isTerminalEvent(event)) {
      // Settled before the caller runs: a throwing callback cannot let the close add a second terminal.
      this.finished = true;
      this.dispose(NORMAL_CLOSURE);
    }
    this.callbacks.onEvent(event);
  }

  private handleClose(close: CloseEvent): void {
    // A bare 1013 is ServerBusy whose frame was lost (the server still closes with it).
    if (this.busyRetryPending || (close.code === TRY_AGAIN_LATER && this.snapshots === 0)) {
      if (this.attempt < this.maxAttempts) {
        this.scheduleRetry("The server is at capacity.");
        return;
      }
      this.finish(localError(SERVER_BUSY, close.reason || "The server is at capacity. Try again in a moment."));
      return;
    }
    if (!this.opened) {
      this.handleConnectFailure(close.reason || `connection closed (code ${close.code})`);
      return;
    }
    this.finish(
      localError(
        CONNECTION_LOST,
        `The trace connection closed before the run finished (code ${close.code}${close.reason ? `: ${close.reason}` : ""}).`,
      ),
    );
  }

  private handleConnectFailure(reason: string): void {
    if (this.attempt < this.maxAttempts) {
      this.scheduleRetry(reason);
      return;
    }
    this.finish(
      localError(
        SERVER_UNREACHABLE,
        `Could not reach the TraceLab backend at ${this.url} after ${this.attempt} attempt(s): ${reason}`,
      ),
    );
  }

  private scheduleRetry(reason: string): void {
    const delayMs = backoffDelay(this.attempt, this.baseBackoffMs, this.maxBackoffMs);
    // Armed before the caller hears of it, so a `cancel()` from `onRetry` clears it.
    this.retryTimer = this.setTimer(() => {
      this.retryTimer = null;
      if (this.isActive) this.connect();
    }, delayMs);
    this.callbacks.onRetry?.({ attempt: this.attempt + 1, maxAttempts: this.maxAttempts, delayMs, reason });
  }

  private finish(event: ErrorEvent): void {
    if (!this.isActive) return;
    this.finished = true;
    this.dispose(NORMAL_CLOSURE);
    this.callbacks.onEvent(event);
  }

  private dispose(code: number): void {
    const socket = this.socket;
    this.socket = null;
    if (!socket) return;
    socket.onopen = null;
    socket.onmessage = null;
    socket.onclose = null;
    if (socket.readyState === SOCKET_CONNECTING || socket.readyState === SOCKET_OPEN) {
      try {
        socket.close(code);
      } catch {
        // Closing a socket that is already going away is harmless.
      }
    }
  }
}

export function openTrace(
  request: TraceStartRequest,
  callbacks: TraceCallbacks,
  options?: TraceClientOptions,
): TraceConnection {
  return new TraceConnection(request, callbacks, options).start();
}
