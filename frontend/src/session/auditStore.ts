/** Valgrind Memcheck audits on the shared on-demand request store. */
import { useStore } from "zustand";
import { requestAudit } from "../api/auditClient";
import type { AuditRequest, AuditResponse } from "../api/contracts";
import {
  createOnDemandStore,
  failureFrom,
  type FailureTitles,
  type OnDemandActions,
  type OnDemandDeps,
  type OnDemandState,
  type RequestFailure,
  type RunSource,
} from "./onDemandStore";

export { isStale } from "./onDemandStore";

export type AuditFailure = RequestFailure;
export type AuditedSource = RunSource;
export type AuditState = OnDemandState<AuditResponse, AuditedSource>;
export type AuditStore = AuditState & OnDemandActions & { run: (code: string, stdin: string) => void };
export type AuditStoreDeps = OnDemandDeps<AuditRequest, AuditResponse>;

const browserDeps: AuditStoreDeps = {
  request: (request, signal) => requestAudit(request, { signal }),
  now: () => performance.now(),
};

const FAILURE_TITLES: FailureTitles = {
  busy: "Server busy",
  unreachable: "Server unreachable",
  rejected: "Audit request rejected",
  protocol: "Unexpected audit report",
  cancelled: "Audit cancelled",
  internal: "Audit failed",
};

export function failureOf(error: unknown): AuditFailure {
  return failureFrom(error, FAILURE_TITLES);
}

export function createAuditStore(deps: AuditStoreDeps = browserDeps) {
  return createOnDemandStore<AuditRequest, AuditResponse, AuditedSource, Pick<AuditStore, "run">>(deps, FAILURE_TITLES, (start) => ({
    run: (code, stdin) => {
      start({ code, stdin: stdin === "" ? null : stdin }, { code, stdin });
    },
  }));
}

export const auditStore = createAuditStore();

export function useAudit<T>(selector: (state: AuditStore) => T): T {
  return useStore(auditStore, selector);
}
