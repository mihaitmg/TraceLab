/**
 * Valgrind Memcheck audits: one request at a time, started on demand. A newer run or
 * a cancel aborts the in-flight request; the last report stays visible (with the
 * source it was produced from, so views can tell when the editor has moved on).
 */
import { createStore, useStore } from "zustand";
import { AuditRequestError, type AuditErrorKind, requestAudit } from "../api/auditClient";
import type { AuditRequest, AuditResponse } from "../api/contracts";

export type AuditRunStatus = "idle" | "running" | "done" | "failed";

export interface AuditFailure {
  kind: AuditErrorKind | "internal";
  title: string;
  detail: string;
}

export interface AuditedSource {
  code: string;
  stdin: string;
}

export interface AuditState {
  status: AuditRunStatus;
  result: AuditResponse | null;
  /** Source and stdin of `result`. */
  source: AuditedSource | null;
  failure: AuditFailure | null;
  durationMs: number | null;
}

export interface AuditActions {
  run: (code: string, stdin: string) => void;
  cancel: () => void;
  clear: () => void;
}

export type AuditStore = AuditState & AuditActions;

export interface AuditStoreDeps {
  request: (request: AuditRequest, signal: AbortSignal) => Promise<AuditResponse>;
  now: () => number;
}

const browserDeps: AuditStoreDeps = {
  request: (request, signal) => requestAudit(request, { signal }),
  now: () => performance.now(),
};

const FAILURE_TITLES: Readonly<Record<AuditFailure["kind"], string>> = {
  busy: "Server busy",
  unreachable: "Server unreachable",
  rejected: "Audit request rejected",
  protocol: "Unexpected audit report",
  cancelled: "Audit cancelled",
  internal: "Audit failed",
};

export function failureOf(error: unknown): AuditFailure {
  if (error instanceof AuditRequestError) return { kind: error.kind, title: FAILURE_TITLES[error.kind], detail: error.message };
  return { kind: "internal", title: FAILURE_TITLES.internal, detail: error instanceof Error ? error.message : String(error) };
}

const initialState = (): AuditState => ({ status: "idle", result: null, source: null, failure: null, durationMs: null });

export function createAuditStore(deps: AuditStoreDeps = browserDeps) {
  let inFlight: AbortController | null = null;

  return createStore<AuditStore>()((set, get) => ({
    ...initialState(),

    run: (code, stdin) => {
      inFlight?.abort();
      const controller = new AbortController();
      inFlight = controller;
      const started = deps.now();
      set({ status: "running", failure: null });
      deps.request({ code, stdin: stdin === "" ? null : stdin }, controller.signal).then(
        (result) => {
          if (inFlight !== controller) return;
          inFlight = null;
          set({ status: "done", result, source: { code, stdin }, failure: null, durationMs: deps.now() - started });
        },
        (error: unknown) => {
          if (inFlight !== controller) return;
          inFlight = null;
          const failure = failureOf(error);
          if (failure.kind === "cancelled") {
            set({ status: get().result ? "done" : "idle" });
            return;
          }
          set({ status: "failed", failure });
        },
      );
    },

    cancel: () => {
      if (!inFlight) return;
      inFlight.abort();
      inFlight = null;
      set({ status: get().result ? "done" : "idle", failure: null });
    },

    clear: () => {
      inFlight?.abort();
      inFlight = null;
      set(initialState());
    },
  }));
}

export const auditStore = createAuditStore();

export function useAudit<T>(selector: (state: AuditStore) => T): T {
  return useStore(auditStore, selector);
}

/** The report was produced from a different source or stdin than the editor holds now. */
export function isStale(state: Pick<AuditState, "source">, code: string, stdin: string): boolean {
  return state.source !== null && (state.source.code !== code || state.source.stdin !== stdin);
}
