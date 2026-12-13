/**
 * An on-demand backend request (Memcheck audit, Callgrind profile): one at a time,
 * started by the user. A newer run or a cancel aborts the in-flight request and its late
 * reply is ignored; the last result stays visible with the source it was produced from,
 * so views can tell when the editor has moved on (`isStale`).
 */
import { createStore, type StoreApi } from "zustand";
import { BackendRequestError, type BackendErrorKind } from "../api/backendRequest";

export type OnDemandStatus = "idle" | "running" | "done" | "failed";

export interface RequestFailure {
  kind: BackendErrorKind | "internal";
  title: string;
  detail: string;
}

export type FailureTitles = Readonly<Record<RequestFailure["kind"], string>>;

/** The editor contents a result was produced from. */
export interface RunSource {
  code: string;
  stdin: string;
}

export interface OnDemandState<Res, Source extends RunSource> {
  status: OnDemandStatus;
  result: Res | null;
  /** Source of `result`. */
  source: Source | null;
  /** Source of the request in flight, while `status` is `running`. */
  pending: Source | null;
  failure: RequestFailure | null;
  durationMs: number | null;
}

export interface OnDemandActions {
  cancel: () => void;
  clear: () => void;
}

export interface OnDemandDeps<Req, Res> {
  request: (request: Req, signal: AbortSignal) => Promise<Res>;
  now: () => number;
}

/** Starts a request for `source`; the factory's `actions` wrap it in typed `run`s. */
export type StartRequest<Req, Source> = (request: Req, source: Source) => void;

export function failureFrom(error: unknown, titles: FailureTitles): RequestFailure {
  if (error instanceof BackendRequestError) return { kind: error.kind, title: titles[error.kind], detail: error.message };
  return { kind: "internal", title: titles.internal, detail: error instanceof Error ? error.message : String(error) };
}

function initialState<Res, Source extends RunSource>(): OnDemandState<Res, Source> {
  return { status: "idle", result: null, source: null, pending: null, failure: null, durationMs: null };
}

export function createOnDemandStore<Req, Res, Source extends RunSource, Actions extends object>(
  deps: OnDemandDeps<Req, Res>,
  titles: FailureTitles,
  actions: (start: StartRequest<Req, Source>) => Actions,
): StoreApi<OnDemandState<Res, Source> & OnDemandActions & Actions> {
  let inFlight: AbortController | null = null;

  type Store = OnDemandState<Res, Source> & OnDemandActions & Actions;
  return createStore<Store>()((set, get) => {
    // TypeScript cannot relate a partial state to a store with the generic `Actions`
    // mixed in; every patch below only touches `OnDemandState` fields.
    const patch = (state: Partial<OnDemandState<Res, Source>>) => {
      set(state as Partial<Store>);
    };
    const start: StartRequest<Req, Source> = (request, source) => {
      inFlight?.abort();
      const controller = new AbortController();
      inFlight = controller;
      const started = deps.now();
      patch({ status: "running", pending: source, failure: null });
      deps.request(request, controller.signal).then(
        (result) => {
          if (inFlight !== controller) return;
          inFlight = null;
          patch({ status: "done", result, source, pending: null, failure: null, durationMs: deps.now() - started });
        },
        (error: unknown) => {
          if (inFlight !== controller) return;
          inFlight = null;
          const failure = failureFrom(error, titles);
          if (failure.kind === "cancelled") {
            patch({ status: get().result ? "done" : "idle", pending: null });
            return;
          }
          patch({ status: "failed", pending: null, failure });
        },
      );
    };

    return {
      ...initialState<Res, Source>(),
      cancel: () => {
        if (!inFlight) return;
        inFlight.abort();
        inFlight = null;
        patch({ status: get().result ? "done" : "idle", pending: null, failure: null });
      },
      clear: () => {
        inFlight?.abort();
        inFlight = null;
        patch(initialState<Res, Source>());
      },
      ...actions(start),
    };
  });
}

/** The result was produced from a different source or stdin than the editor holds now. */
export function isStale(state: { source: RunSource | null }, code: string, stdin: string): boolean {
  return state.source !== null && (state.source.code !== code || state.source.stdin !== stdin);
}
