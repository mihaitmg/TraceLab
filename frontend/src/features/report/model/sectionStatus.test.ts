import { describe, expect, it } from "vitest";
import { auditResult, profileResult } from "../testing/fixtures";
import { badgeLabel, needsRun, sectionStatus, type StatusInput } from "./sectionStatus";

const CODE = "int main(void) { return 0; }\n";

function input(overrides: Partial<StatusInput> = {}): StatusInput {
  return {
    demo: false,
    workspace: { code: CODE, stdin: "", window: null },
    trace: { status: "idle", frameCount: 0, terminal: null, lastRequest: null, traceMode: "into", failure: null },
    audit: { status: "idle", result: null, source: null, failure: null },
    profile: { status: "idle", result: null, source: null, failure: null },
    profileOptions: { simulateCache: true, bindNow: true },
    ...overrides,
  };
}

const completedTrace: StatusInput["trace"] = {
  status: "completed",
  frameCount: 1,
  terminal: { event: "completed", total_steps: 1, exit_code: 0, signal: null, stdout_delta: null, heap_exit: null, window: null },
  lastRequest: { action: "start", code: CODE, stdin: null, trace_mode: "into" },
  traceMode: "into",
  failure: null,
};

describe("sectionStatus", () => {
  it("always has the source ready", () => {
    expect(sectionStatus("source", input())).toEqual({ kind: "ready", partial: null });
  });

  it("reports a trace that never ran as missing", () => {
    expect(sectionStatus("trace", input()).kind).toBe("missing");
  });

  it("reports a completed trace of the same request as ready", () => {
    expect(sectionStatus("trace", input({ trace: completedTrace }))).toEqual({ kind: "ready", partial: null });
  });

  it("marks the trace outdated when the trace mode changed", () => {
    const status = sectionStatus("trace", input({ trace: { ...completedTrace, traceMode: "over" } }));
    expect(status.kind).toBe("outdated");
    expect(status.kind === "outdated" && status.reason).toMatch(/mode/i);
  });

  it("marks the trace outdated when the recording window changed", () => {
    const status = sectionStatus("trace", input({ workspace: { code: CODE, stdin: "", window: { start: { line: 1, hit: 1 } } }, trace: completedTrace }));
    expect(status.kind).toBe("outdated");
    expect(status.kind === "outdated" && status.reason).toMatch(/window/i);
  });

  it("marks the trace outdated when the source changed", () => {
    const status = sectionStatus("trace", input({ workspace: { code: "int x;\n", stdin: "", window: null }, trace: completedTrace }));
    expect(status.kind).toBe("outdated");
  });

  it("keeps a trace that hit the step limit as a partial result", () => {
    const status = sectionStatus("trace", input({
      trace: { ...completedTrace, status: "failed", terminal: { event: "error", error_type: "StepLimitExceeded", detail: "Stopped after 5000 steps." } },
    }));
    expect(status.kind).toBe("ready");
    expect(status.kind === "ready" && status.partial).toMatch(/5000 steps/);
  });

  describe("recording windows", () => {
    const windowed = (window: NonNullable<StatusInput["workspace"]["window"]>, outcome: { start_reached: boolean; stop_reached: boolean; stop_line: number | null }, frameCount = completedTrace.frameCount): Pick<StatusInput, "workspace" | "trace"> => ({
      workspace: { code: CODE, stdin: "", window },
      trace: {
        ...completedTrace,
        frameCount,
        terminal: { event: "completed", total_steps: frameCount, exit_code: 0, signal: null, stdout_delta: null, heap_exit: null, window: { ...outcome, tail_fast_forwarded: outcome.stop_reached } },
        lastRequest: { action: "start", code: CODE, stdin: null, trace_mode: "into", window },
      },
    });

    it("keeps a completed trace whose window start was never reached, with no steps, as partial", () => {
      const status = sectionStatus("trace", input(windowed({ start: { line: 7, hit: 1 } }, { start_reached: false, stop_reached: false, stop_line: null }, 0)));
      expect(status).toEqual({ kind: "ready", partial: "The recording window's start was never reached." });
    });

    it("still re-runs a zero-step trace whose source changed", () => {
      const state = windowed({ start: { line: 7, hit: 1 } }, { start_reached: false, stop_reached: false, stop_line: null }, 0);
      expect(sectionStatus("trace", input({ ...state, workspace: { ...state.workspace, code: "int y;\n" } })).kind).toBe("outdated");
    });

    it("marks a trace whose program ended before the requested stop as partial", () => {
      const status = sectionStatus("trace", input(windowed({ start: { line: 1, hit: 1 }, stop: { line: 9, hit: 2 } }, { start_reached: true, stop_reached: false, stop_line: null })));
      expect(status).toEqual({ kind: "ready", partial: "The program ended before the recording window's stop (line 9)." });
    });

    it("keeps a stop-only window whose stop was reached as a whole result", () => {
      const status = sectionStatus("trace", input(windowed({ stop: { line: 9, hit: 1 } }, { start_reached: true, stop_reached: true, stop_line: 9 })));
      expect(status).toEqual({ kind: "ready", partial: null });
    });

    it("marks a live trace recording another window as outdated, not running", () => {
      const state = windowed({ start: { line: 1, hit: 1 } }, { start_reached: true, stop_reached: false, stop_line: null });
      const status = sectionStatus("trace", input({ ...state, workspace: { ...state.workspace, window: { start: { line: 2, hit: 1 } } }, trace: { ...state.trace, status: "streaming", terminal: null } }));
      expect(status.kind).toBe("outdated");
      expect(sectionStatus("trace", input({ ...state, trace: { ...state.trace, status: "streaming", terminal: null } })).kind).toBe("running");
    });
  });

  it("reports a compile error as failed", () => {
    const status = sectionStatus("trace", input({
      trace: { ...completedTrace, status: "failed", frameCount: 0, terminal: { event: "compile_error", stderr: "main.c:1: error" }, failure: { kind: "compile", errorType: "CompileError", title: "Compilation failed", detail: "main.c:1: error" } },
    }));
    expect(status).toEqual({ kind: "failed", title: "Compilation failed", detail: "main.c:1: error" });
  });

  it("marks a stale audit outdated and a fresh one ready", () => {
    const fresh = { status: "done" as const, result: auditResult(), source: { code: CODE, stdin: "" }, failure: null };
    expect(sectionStatus("audit", input({ audit: fresh }))).toEqual({ kind: "ready", partial: null });
    expect(sectionStatus("audit", input({ audit: { ...fresh, source: { code: "x", stdin: "" } } })).kind).toBe("outdated");
  });

  it("keeps an audit whose report was cut off as partial", () => {
    const cut = auditResult({ detail: "The Memcheck report was cut off; only the diagnostics read are shown." });
    const status = sectionStatus("audit", input({ audit: { status: "done", result: cut, source: { code: CODE, stdin: "" }, failure: null } }));
    expect(status).toEqual({ kind: "ready", partial: "The Memcheck report was cut off; only the diagnostics read are shown." });
  });

  it("keeps a timed-out audit as partial", () => {
    const status = sectionStatus("audit", input({ audit: { status: "done", result: auditResult({ status: "timeout" }), source: { code: CODE, stdin: "" }, failure: null } }));
    expect(status.kind === "ready" && status.partial).toBeTruthy();
  });

  it("marks the profile outdated when the cache option differs from the result", () => {
    const profile = { status: "done" as const, result: profileResult({ cache: null }), source: { code: CODE, stdin: "", simulateCache: false, bindNow: true }, failure: null };
    const status = sectionStatus("profile", input({ profile }));
    expect(status.kind).toBe("outdated");
    expect(status.kind === "outdated" && status.reason).toMatch(/cache/i);
  });

  it("marks the profile outdated when LD_BIND_NOW differs", () => {
    const profile = { status: "done" as const, result: profileResult({ bind_now: false }), source: { code: CODE, stdin: "", simulateCache: true, bindNow: false }, failure: null };
    const status = sectionStatus("profile", input({ profile }));
    expect(status.kind === "outdated" && status.reason).toMatch(/LD_BIND_NOW/);
  });

  it("reports a running store as running", () => {
    expect(sectionStatus("audit", input({ audit: { status: "running", result: null, source: null, failure: null } })).kind).toBe("running");
    expect(sectionStatus("trace", input({ trace: { ...completedTrace, status: "streaming" } })).kind).toBe("running");
  });

  it("reports a failed request with its title", () => {
    const status = sectionStatus("profile", input({ profile: { status: "failed", result: null, source: null, failure: { kind: "busy", title: "Server busy", detail: "Try again" } } }));
    expect(status).toEqual({ kind: "failed", title: "Server busy", detail: "Try again" });
  });

  it("needs the backend for audit and profile in the static demo", () => {
    expect(sectionStatus("audit", input({ demo: true })).kind).toBe("needsBackend");
    expect(sectionStatus("profile", input({ demo: true })).kind).toBe("needsBackend");
    expect(sectionStatus("trace", input({ demo: true, trace: completedTrace })).kind).toBe("ready");
  });
});

describe("badgeLabel and needsRun", () => {
  it("uses the exact badge copy", () => {
    expect(badgeLabel({ kind: "ready", partial: null })).toBe("Ready");
    expect(badgeLabel({ kind: "ready", partial: "timeout" })).toBe("Partial");
    expect(badgeLabel({ kind: "outdated", reason: "x" })).toBe("Outdated — will re-run");
    expect(badgeLabel({ kind: "missing" })).toBe("Not run — will run");
    expect(badgeLabel({ kind: "needsBackend" })).toBe("Needs backend");
    expect(badgeLabel({ kind: "running" })).toBe("Running…");
    expect(badgeLabel({ kind: "failed", title: "t", detail: "d" })).toBe("Failed");
  });

  it("runs outdated, missing and failed sections only", () => {
    expect(needsRun({ kind: "outdated", reason: "x" })).toBe(true);
    expect(needsRun({ kind: "missing" })).toBe(true);
    expect(needsRun({ kind: "failed", title: "t", detail: "d" })).toBe(true);
    expect(needsRun({ kind: "ready", partial: null })).toBe(false);
    expect(needsRun({ kind: "running" })).toBe(false);
    expect(needsRun({ kind: "needsBackend" })).toBe(false);
  });
});
