/**
 * Runs the analyses an export still needs, one after another (trace, audit, profile),
 * through the same stores the tabs use, so every result also shows in its tab. Each step
 * runs the program captured when the export started; a run already in flight for that
 * program is awaited instead of restarted. A failed step does not stop the next one, and
 * an abort cancels the running step and every planned step it never reached. `skipped`
 * stays only on steps outside the plan (their sections needed no run).
 */
import type { StoreApi } from "zustand";
import type { RecordingWindow } from "../../../api/contracts";
import type { AuditStore } from "../../../session/auditStore";
import type { RunSource } from "../../../session/onDemandStore";
import type { ProfileStore } from "../../../session/profileStore";
import type { ProfileViewState } from "../../../session/profileViewStore";
import type { TraceStore } from "../../../session/traceStore";
import { verdictOf } from "../../audit/auditModel";
import { isPartial } from "../../profile/profileModel";
import type { ProfileRunOptions } from "../model/reportTypes";
import { sameWindow, traceFacts, tracePartial } from "../model/sectionStatus";

export type StepId = "trace" | "audit" | "profile";
export type StepOutcome = { kind: "ok"; partial: string | null } | { kind: "failed"; title: string; detail: string } | { kind: "cancelled" } | { kind: "skipped" };

export interface AutoRunStores {
  trace: StoreApi<TraceStore>;
  audit: StoreApi<AuditStore>;
  profile: StoreApi<ProfileStore>;
  profileView: StoreApi<ProfileViewState>;
}

export interface AutoRunPlan {
  steps: readonly StepId[];
  code: string;
  stdin: string;
  /** The recording window the trace step records. */
  window: RecordingWindow | null;
  profile: ProfileRunOptions;
}

export interface Progress {
  index: number;
  total: number;
  step: StepId;
  label: string;
}

export const STEP_ORDER: readonly StepId[] = ["trace", "audit", "profile"];

const STEP_LABELS: Readonly<Record<StepId, string>> = {
  trace: "Running execution trace…",
  audit: "Running memory audit…",
  profile: "Running CPU & cache profile…",
};

export function progressLabel(index: number, total: number, step: StepId): string {
  return `${String(index)}/${String(total)} ${STEP_LABELS[step]}`;
}

/** Resolves once `done(state)` holds (checked now and on every change), or on abort. */
function waitFor<S>(store: StoreApi<S>, done: (state: S) => boolean, signal: AbortSignal): Promise<"done" | "aborted"> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve("aborted");
      return;
    }
    if (done(store.getState())) {
      resolve("done");
      return;
    }
    const finish = (how: "done" | "aborted") => {
      unsubscribe();
      signal.removeEventListener("abort", onAbort);
      resolve(how);
    };
    const onAbort = () => {
      finish("aborted");
    };
    const unsubscribe = store.subscribe((state) => {
      if (done(state)) finish("done");
    });
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

const isLive = (s: TraceStore) => s.status === "connecting" || s.status === "streaming";

async function runTrace(plan: AutoRunPlan, store: StoreApi<TraceStore>, signal: AbortSignal): Promise<StepOutcome> {
  const current = store.getState();
  const request = current.lastRequest;
  const sameRun =
    isLive(current) &&
    request?.code === plan.code &&
    (request.stdin ?? "") === plan.stdin &&
    (request.trace_mode ?? "into") === current.traceMode &&
    sameWindow(request.window, plan.window);
  if (!sameRun) store.getState().run(plan.code, plan.stdin);
  if ((await waitFor(store, (s) => !isLive(s), signal)) === "aborted") {
    store.getState().cancel();
    return { kind: "cancelled" };
  }
  const s = store.getState();
  if (s.status === "completed") return { kind: "ok", partial: tracePartial(traceFacts(s)) };
  if (s.status === "cancelled") return { kind: "cancelled" };
  const failure = s.failure;
  if (s.frames.length > 0 && failure?.kind === "runtime") return { kind: "ok", partial: tracePartial(traceFacts(s)) };
  return { kind: "failed", title: failure?.title ?? "Trace failed", detail: failure?.detail ?? "" };
}

type OnDemandStore = AuditStore | ProfileStore;

/** Awaits the request `start` issues (or the matching one in flight) and judges its result. */
async function runRequest<S extends OnDemandStore>(
  store: StoreApi<S>,
  inFlight: (pending: S["pending"]) => boolean,
  start: () => void,
  judge: (result: NonNullable<S["result"]>) => StepOutcome,
  signal: AbortSignal,
): Promise<StepOutcome> {
  const before = store.getState();
  const awaited = before.status === "running" && before.pending !== null && inFlight(before.pending);
  const previous = awaited ? before.result : null;
  if (!awaited) start();
  const started = store.getState().result;
  if ((await waitFor(store, (s) => s.status !== "running", signal)) === "aborted") {
    store.getState().cancel();
    return { kind: "cancelled" };
  }
  const s = store.getState();
  if (s.status === "failed") return { kind: "failed", title: s.failure?.title ?? "Request failed", detail: s.failure?.detail ?? "" };
  // No new result: the request was cancelled from its tab.
  if (s.result === null || s.result === (awaited ? previous : started)) return { kind: "cancelled" };
  return judge(s.result);
}

const sameSource = (plan: AutoRunPlan) => (source: RunSource | null) => source !== null && source.code === plan.code && source.stdin === plan.stdin;

export async function runMissing(plan: AutoRunPlan, stores: AutoRunStores, signal: AbortSignal, onProgress: (progress: Progress) => void): Promise<Record<StepId, StepOutcome>> {
  const outcomes: Record<StepId, StepOutcome> = { trace: { kind: "skipped" }, audit: { kind: "skipped" }, profile: { kind: "skipped" } };
  const steps = STEP_ORDER.filter((step) => plan.steps.includes(step));
  const matches = sameSource(plan);

  for (const [i, step] of steps.entries()) {
    if (signal.aborted) {
      for (const unreached of steps.slice(i)) outcomes[unreached] = { kind: "cancelled" };
      break;
    }
    onProgress({ index: i + 1, total: steps.length, step, label: progressLabel(i + 1, steps.length, step) });
    if (step === "trace") {
      outcomes.trace = await runTrace(plan, stores.trace, signal);
    } else if (step === "audit") {
      outcomes.audit = await runRequest(
        stores.audit,
        matches,
        () => {
          stores.audit.getState().run(plan.code, plan.stdin);
        },
        (result) => {
          if (result.status === "compile_error" || result.status === "error") return { kind: "failed", title: verdictOf(result).title, detail: result.compile_error ?? verdictOf(result).detail };
          return { kind: "ok", partial: result.status === "timeout" ? verdictOf(result).detail : null };
        },
        signal,
      );
    } else {
      const { simulateCache, bindNow } = plan.profile;
      // The CPU & cache tab shows the options this profile ran with.
      stores.profileView.setState({ simulateCache, bindNow });
      outcomes.profile = await runRequest(
        stores.profile,
        (pending) => matches(pending) && pending?.simulateCache === simulateCache && pending.bindNow === bindNow,
        () => {
          stores.profile.getState().run(plan.code, plan.stdin, simulateCache, bindNow);
        },
        (result) => {
          if (result.status === "compile_error") return { kind: "failed", title: "Compilation failed", detail: result.compile_error ?? "" };
          if (result.status === "error") return { kind: "failed", title: "Profile failed", detail: result.detail ?? "" };
          return { kind: "ok", partial: isPartial(result) ? "The profile covers only part of the run." : null };
        },
        signal,
      );
    }
  }
  return outcomes;
}
