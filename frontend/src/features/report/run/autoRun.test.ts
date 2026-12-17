import { afterEach, describe, expect, it, vi } from "vitest";
import { BackendRequestError } from "../../../api/backendRequest";
import type { AuditRequest, AuditResponse, ProfileRequest, ProfileResponse, TraceStartRequest } from "../../../api/contracts";
import type { TraceCallbacks, TraceConnection } from "../../../api/traceClient";
import { createAuditStore } from "../../../session/auditStore";
import { createProfileStore } from "../../../session/profileStore";
import { PROFILE_VIEW_DEFAULTS, profileViewStore } from "../../../session/profileViewStore";
import { createTraceStore } from "../../../session/traceStore";
import { workspaceStore } from "../../../session/workspaceStore";
import { auditResult, profileResult, snapshot } from "../testing/fixtures";
import { type AutoRunPlan, type Progress, runMissing } from "./autoRun";

interface Deferred<Req, Res> {
  request: Req;
  signal: AbortSignal;
  resolve: (r: Res) => void;
  reject: (e: unknown) => void;
}

function setup() {
  const traces: { request: TraceStartRequest; callbacks: TraceCallbacks; cancel: ReturnType<typeof vi.fn> }[] = [];
  const audits: Deferred<AuditRequest, AuditResponse>[] = [];
  const profiles: Deferred<ProfileRequest, ProfileResponse>[] = [];
  const trace = createTraceStore({
    open: (request, callbacks) => {
      const entry = { request, callbacks, cancel: vi.fn() };
      traces.push(entry);
      return { cancel: entry.cancel } as unknown as TraceConnection;
    },
    setTimer: (fn) => setTimeout(fn, 0),
    clearTimer: (h) => {
      clearTimeout(h as number);
    },
    setRepeating: () => 0,
    clearRepeating: () => undefined,
  });
  const audit = createAuditStore({ request: (request, signal) => new Promise((resolve, reject) => audits.push({ request, signal, resolve, reject })), now: () => 0 });
  const profile = createProfileStore({ request: (request, signal) => new Promise((resolve, reject) => profiles.push({ request, signal, resolve, reject })), now: () => 0 });
  return { stores: { trace, audit, profile, profileView: profileViewStore }, traces, audits, profiles };
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const CODE = "int main(void) { return 0; }\n";
const plan = (steps: AutoRunPlan["steps"], window: AutoRunPlan["window"] = null): AutoRunPlan => ({ steps, code: CODE, stdin: "", window, profile: { simulateCache: true, bindNow: false } });
const completed = { event: "completed" as const, total_steps: 1, exit_code: 0, signal: null, stdout_delta: null, heap_exit: null, window: null };

afterEach(() => {
  profileViewStore.setState(PROFILE_VIEW_DEFAULTS);
});

describe("runMissing", () => {
  it("runs trace, audit and profile in order and reports progress", async () => {
    const { stores, traces, audits, profiles } = setup();
    const progress: Progress[] = [];
    const done = runMissing(plan(["profile", "trace", "audit"]), stores, new AbortController().signal, (p) => progress.push(p));
    expect(traces).toHaveLength(1);
    expect(traces[0]?.request.code).toBe(CODE);
    traces[0]?.callbacks.onEvent(snapshot(1, 1));
    traces[0]?.callbacks.onEvent(completed);
    await settle();
    expect(audits).toHaveLength(1);
    audits[0]?.resolve(auditResult());
    await settle();
    expect(profiles).toHaveLength(1);
    expect(profiles[0]?.request).toMatchObject({ code: CODE, simulate_cache: true, bind_now: false });
    profiles[0]?.resolve(profileResult());
    const outcomes = await done;
    expect(progress.map((p) => p.label)).toEqual(["1/3 Running execution trace…", "2/3 Running memory audit…", "3/3 Running CPU & cache profile…"]);
    expect(outcomes).toEqual({ trace: { kind: "ok", partial: null }, audit: { kind: "ok", partial: null }, profile: { kind: "ok", partial: null } });
  });

  it("keeps going after a failed step", async () => {
    const { stores, audits, profiles } = setup();
    const done = runMissing(plan(["audit", "profile"]), stores, new AbortController().signal, () => undefined);
    audits[0]?.reject(new BackendRequestError("busy", "All workers are busy."));
    await settle();
    profiles[0]?.resolve(profileResult());
    const outcomes = await done;
    expect(outcomes.audit).toEqual({ kind: "failed", title: "Server busy", detail: "All workers are busy." });
    expect(outcomes.profile.kind).toBe("ok");
    expect(outcomes.trace).toEqual({ kind: "skipped" });
  });

  it("cancels the running step and every planned step it never reached", async () => {
    const { stores, audits, profiles } = setup();
    const controller = new AbortController();
    const cancel = vi.spyOn(stores.audit.getState(), "cancel");
    const done = runMissing(plan(["audit", "profile"]), stores, controller.signal, () => undefined);
    controller.abort();
    const outcomes = await done;
    expect(cancel).toHaveBeenCalledOnce();
    expect(audits[0]?.signal.aborted).toBe(true);
    expect(outcomes).toMatchObject({ audit: { kind: "cancelled" }, profile: { kind: "cancelled" } });
    expect(profiles).toHaveLength(0);
  });

  it("keeps steps outside the plan skipped when a run is cancelled", async () => {
    const { stores } = setup();
    const controller = new AbortController();
    const done = runMissing(plan(["audit"]), stores, controller.signal, () => undefined);
    controller.abort();
    expect(await done).toEqual({ trace: { kind: "skipped" }, audit: { kind: "cancelled" }, profile: { kind: "skipped" } });
  });

  it("cancels every planned step when the signal is already aborted", async () => {
    const { stores, audits } = setup();
    const controller = new AbortController();
    controller.abort();
    const outcomes = await runMissing(plan(["audit", "profile"]), stores, controller.signal, () => undefined);
    expect(outcomes).toEqual({ trace: { kind: "skipped" }, audit: { kind: "cancelled" }, profile: { kind: "cancelled" } });
    expect(audits).toHaveLength(0);
  });

  it("keeps a trace that hit the step limit as a partial result", async () => {
    const { stores, traces } = setup();
    const done = runMissing(plan(["trace"]), stores, new AbortController().signal, () => undefined);
    traces[0]?.callbacks.onEvent(snapshot(1, 1));
    traces[0]?.callbacks.onEvent({ event: "error", error_type: "StepLimitExceeded", detail: "Stopped after 1 step." });
    const outcomes = await done;
    expect(outcomes.trace).toEqual({ kind: "ok", partial: "StepLimitExceeded: Stopped after 1 step." });
  });

  it("reports a trace that did not compile as failed", async () => {
    const { stores, traces } = setup();
    const done = runMissing(plan(["trace"]), stores, new AbortController().signal, () => undefined);
    traces[0]?.callbacks.onEvent({ event: "compile_error", stderr: "main.c:1: error: expected ';'" });
    expect((await done).trace).toEqual({ kind: "failed", title: "Compilation failed", detail: "main.c:1: error: expected ';'" });
  });

  it("keeps an audit whose report was cut off as a partial result", async () => {
    const { stores, audits } = setup();
    const done = runMissing(plan(["audit"]), stores, new AbortController().signal, () => undefined);
    audits[0]?.resolve(auditResult({ detail: "The Memcheck report was cut off; only the diagnostics read are shown." }));
    expect((await done).audit).toEqual({ kind: "ok", partial: "The Memcheck report was cut off; only the diagnostics read are shown." });
  });

  it("reports an audit whose program did not compile as failed", async () => {
    const { stores, audits } = setup();
    const done = runMissing(plan(["audit"]), stores, new AbortController().signal, () => undefined);
    audits[0]?.resolve(auditResult({ status: "compile_error", compile_error: "error: x" }));
    expect((await done).audit).toEqual({ kind: "failed", title: "Compilation failed", detail: "error: x" });
  });

  it("waits for an audit already running on the same source instead of restarting it", async () => {
    const { stores, audits } = setup();
    stores.audit.getState().run(CODE, "");
    const done = runMissing(plan(["audit"]), stores, new AbortController().signal, () => undefined);
    await settle();
    expect(audits).toHaveLength(1);
    audits[0]?.resolve(auditResult());
    expect((await done).audit.kind).toBe("ok");
  });

  it("restarts an audit already running on another source", async () => {
    const { stores, audits } = setup();
    stores.audit.getState().run("other", "");
    const done = runMissing(plan(["audit"]), stores, new AbortController().signal, () => undefined);
    expect(audits).toHaveLength(2);
    expect(audits[0]?.signal.aborted).toBe(true);
    audits[1]?.resolve(auditResult());
    expect((await done).audit.kind).toBe("ok");
  });

  it("waits for a trace already running on the same program and window", async () => {
    const { stores, traces } = setup();
    workspaceStore.setState({ window: { start: { line: 1, hit: 1 } } });
    stores.trace.getState().run(CODE, "");
    const done = runMissing(plan(["trace"], { start: { line: 1, hit: 1 } }), stores, new AbortController().signal, () => undefined);
    expect(traces).toHaveLength(1);
    traces[0]?.callbacks.onEvent(snapshot(1, 1));
    traces[0]?.callbacks.onEvent(completed);
    await expect(done).resolves.toMatchObject({ trace: { kind: "ok" } });
    workspaceStore.setState({ window: null });
  });

  it("restarts a trace already running with another recording window", async () => {
    const { stores, traces } = setup();
    workspaceStore.setState({ window: { start: { line: 1, hit: 1 } } });
    stores.trace.getState().run(CODE, "");
    workspaceStore.setState({ window: { start: { line: 2, hit: 1 } } });
    const done = runMissing(plan(["trace"], { start: { line: 2, hit: 1 } }), stores, new AbortController().signal, () => undefined);
    expect(traces).toHaveLength(2);
    expect(traces[1]?.request.window).toEqual({ start: { line: 2, hit: 1 } });
    traces[1]?.callbacks.onEvent(snapshot(1, 2));
    traces[1]?.callbacks.onEvent(completed);
    await expect(done).resolves.toMatchObject({ trace: { kind: "ok" } });
    workspaceStore.setState({ window: null });
  });

  it("writes the profile options to the CPU & cache tab before running", () => {
    const { stores } = setup();
    void runMissing(plan(["profile"]), stores, new AbortController().signal, () => undefined);
    expect(profileViewStore.getState()).toMatchObject({ simulateCache: true, bindNow: false });
  });

  it("sends the captured program to every step even if the editor changes", async () => {
    const { stores, traces, audits } = setup();
    const done = runMissing(plan(["trace", "audit"]), stores, new AbortController().signal, () => undefined);
    workspaceStore.setState({ code: "edited while running" });
    traces[0]?.callbacks.onEvent(snapshot(1, 1));
    traces[0]?.callbacks.onEvent(completed);
    await settle();
    expect(audits[0]?.request.code).toBe(CODE);
    audits[0]?.resolve(auditResult());
    await done;
  });
});
