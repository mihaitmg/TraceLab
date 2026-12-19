import { afterEach, describe, expect, it } from "vitest";
import { auditStore } from "../../../session/auditStore";
import { profileStore } from "../../../session/profileStore";
import { traceStore } from "../../../session/traceStore";
import { workspaceStore } from "../../../session/workspaceStore";
import { auditResult, heapStats, profileResult, snapshot } from "../testing/fixtures";
import { buildReport, type ReportInput, type ReportMeta, type ReportOptions } from "./buildReport";
import { collectInput, reportMeta } from "./collectInput";
import { renderReport } from "../format";
import type { SectionId } from "./reportTypes";

const CODE = "int main(void) {\n  int a = 1;\n  return a;\n}\n";

const meta: ReportMeta = { generatedAt: "2026-12-13T10:00:00.000Z", tracelabVersion: "0.1.0", sourceSha256: "ab".repeat(32), compileFlags: ["-g3"], sourceName: "main.c", demo: false };

function input(overrides: Partial<ReportInput> = {}): ReportInput {
  return {
    workspace: { code: CODE, stdin: "", sourceName: "main.c", presetId: null, window: null },
    trace: {
      frames: [snapshot(1, 2, { heap: heapStats({ live_bytes: 64, peak_bytes: 64 }), stdout_delta: "hi\n" }), snapshot(2, 3, { heap: heapStats({ live_bytes: 0, peak_bytes: 64 }) })],
      terminal: { event: "completed", total_steps: 2, exit_code: 0, signal: null, stdout_delta: "bye\n", heap_exit: null, window: null },
      request: { action: "start", code: CODE, stdin: null, trace_mode: "into" },
      partial: null,
    },
    audit: { result: auditResult({ stdout: "audit out", log: "==12== Memcheck\n==12== ERROR SUMMARY: 1\n" }), source: { code: CODE, stdin: "" }, durationMs: 900 },
    profile: { result: profileResult(), source: { code: CODE, stdin: "", simulateCache: true, bindNow: true }, durationMs: 1200 },
    demo: false,
    ...overrides,
  };
}

function options(sections: SectionId[], appendices: ReportOptions["appendices"] = new Set()): ReportOptions {
  return { sections: new Set(sections), appendices };
}

describe("buildReport", () => {
  it("fills the executive summary from every section", () => {
    const report = buildReport(input(), options(["source", "trace", "audit", "profile"]), meta);
    expect(report.summary).toMatchObject({ exitStatus: "exit code 0", memcheckErrors: 3, leakedBytes: 40, leakRecords: 1, peakHeapBytes: 64, totalIr: 1000, hotFunction: "main" });
    expect(report.summary.i1MissRate).toBeCloseTo(0.01);
    expect(report.trace?.stdout).toBe("hi\nbye\n");
    expect(report.trace?.coverage.candidateLines).toBe(2);
    expect(report.methodology).toMatchObject({ traceMode: "into", bindNow: true, callGraphReliable: true });
    expect(report.methodology.cache?.levels).toHaveLength(3);
    expect(report.source.lines).toBe(4);
  });

  it("leaves out a section that is not selected", () => {
    const report = buildReport(input(), options(["source", "trace", "audit"]), meta);
    expect(report.profile).toBeNull();
    expect(report.summary.totalIr).toBeNull();
    expect(report.summary.i1MissRate).toBeNull();
  });

  it("exports only the appendices the dialog offers for the selected sections", () => {
    const all = new Set(["fullTables", "stackTraces", "rawLogs"] as const);
    const json = (sections: SectionId[]) => {
      const file = renderReport("json", buildReport(input(), options(sections, all), meta), {});
      return JSON.parse(file.body as string) as { options: { appendices: string[] }; appendices: { fullTables: boolean; stackTraces: boolean; rawLogs: unknown } };
    };
    const sourceOnly = json(["source"]);
    expect(sourceOnly.options.appendices).toEqual([]);
    expect(sourceOnly.appendices).toEqual({ fullTables: false, stackTraces: false, rawLogs: null });

    const traceOnly = json(["source", "trace"]);
    expect(traceOnly.options.appendices).toEqual(["rawLogs"]);
    expect(traceOnly.appendices.fullTables).toBe(false);
    expect(traceOnly.appendices.stackTraces).toBe(false);
    expect(traceOnly.appendices.rawLogs).not.toBeNull();

    const everything = json(["source", "trace", "audit", "profile"]);
    expect(everything.options.appendices).toEqual(["fullTables", "stackTraces", "rawLogs"]);
    expect(everything.appendices).toMatchObject({ fullTables: true, stackTraces: true });
  });

  it("collects the raw logs only when that appendix is chosen", () => {
    expect(buildReport(input(), options(["trace"]), meta).appendices.rawLogs).toBeNull();
    const logs = buildReport(input(), options(["trace"], new Set(["rawLogs"])), meta).appendices.rawLogs ?? [];
    expect(logs.map((l) => l.text)).toContain("hi\nbye\n");
  });

  it("passes the backend's cleaned Valgrind log through unchanged", () => {
    const logs = buildReport(input(), options(["audit"], new Set(["rawLogs"])), meta).appendices.rawLogs ?? [];
    expect(logs.find((l) => l.label.includes("Memcheck log"))?.text).toBe("==12== Memcheck\n==12== ERROR SUMMARY: 1\n");
  });

  it("excludes and reports a section produced from another source", () => {
    const report = buildReport(input({ audit: { result: auditResult(), source: { code: "int x;", stdin: "" }, durationMs: null } }), options(["audit", "profile"]), meta);
    expect(report.audit).toBeNull();
    expect(report.failures).toHaveLength(1);
    expect(report.failures[0]).toMatchObject({ section: "audit", title: "Produced from a different source" });
    expect(report.profile).not.toBeNull();
  });

  it("reports an audit that did not compile as a failure", () => {
    const report = buildReport(input({ audit: { result: auditResult({ status: "compile_error", compile_error: "error: x" }), source: { code: CODE, stdin: "" }, durationMs: null } }), options(["audit"]), meta);
    expect(report.audit).toBeNull();
    expect(report.failures[0]).toMatchObject({ section: "audit", title: "Compilation failed" });
  });

  it("keeps a failure the caller already knows instead of adding another", () => {
    const report = buildReport(input({ profile: null }), options(["profile"]), meta, [{ section: "profile", title: "Server busy", detail: "Try later" }]);
    expect(report.failures).toEqual([{ section: "profile", title: "Server busy", detail: "Try later" }]);
  });
});

describe("a trace that recorded no step", () => {
  const empty = input({
    trace: {
      frames: [],
      terminal: { event: "completed", total_steps: 0, exit_code: 0, signal: null, stdout_delta: "out\n", heap_exit: null, window: { start_reached: false, stop_reached: false, stop_line: null, tail_fast_forwarded: false } },
      request: { action: "start", code: CODE, stdin: null, trace_mode: "into", window: { start: { line: 3, hit: 1 } } },
      partial: "The recording window's start was never reached.",
    },
  });

  it("is reported with its reason, not dropped", () => {
    const report = buildReport(empty, options(["source", "trace"]), meta);
    expect(report.trace).toMatchObject({ steps: 0, partial: "The recording window's start was never reached.", stdout: "out\n" });
    expect(report.failures).toEqual([]);
  });

  it.each(["pdf", "html", "latex", "markdown", "csv", "json", "sarif"] as const)("renders as %s", (format) => {
    const report = buildReport(empty, options(["source", "trace", "audit"]), meta);
    expect(() => renderReport(format, report, { audit: auditResult() })).not.toThrow();
  });
});

describe("collectInput", () => {
  afterEach(() => {
    traceStore.getState().reset();
    auditStore.getState().clear();
    profileStore.getState().clear();
  });

  it("reads the session stores", () => {
    workspaceStore.setState({ code: CODE, stdin: "", sourceName: "prog.c" });
    const frames = [snapshot(1, 2)];
    traceStore.setState({ status: "completed", frames, terminal: null, lastRequest: { action: "start", code: CODE, stdin: null, trace_mode: "into" } });
    auditStore.setState({ status: "done", result: auditResult(), source: { code: CODE, stdin: "" }, durationMs: 5 });
    const collected = collectInput();
    expect(collected.workspace.sourceName).toBe("prog.c");
    expect(collected.trace?.frames).toBe(frames);
    expect(collected.audit?.durationMs).toBe(5);
    expect(collected.profile).toBeNull();
  });

  it("keeps a completed trace that recorded no step, because its window never opened", () => {
    const window = { start: { line: 3, hit: 1 } };
    workspaceStore.setState({ code: CODE, stdin: "", sourceName: "prog.c", window });
    traceStore.setState({
      status: "completed",
      frames: [],
      terminal: { event: "completed", total_steps: 0, exit_code: 0, signal: null, stdout_delta: "out\n", heap_exit: null, window: { start_reached: false, stop_reached: false, stop_line: null, tail_fast_forwarded: false } },
      lastRequest: { action: "start", code: CODE, stdin: null, trace_mode: "into", window },
    });
    const collected = collectInput();
    expect(collected.trace).toMatchObject({ frames: [], partial: "The recording window's start was never reached." });
    workspaceStore.setState({ window: null });
  });

  it("reports the program captured when the export started, not later edits", () => {
    workspaceStore.setState({ code: "edited", stdin: "" });
    expect(collectInput({ code: CODE, stdin: "in" }).workspace).toMatchObject({ code: CODE, stdin: "in" });
  });
});

describe("reportMeta", () => {
  it("hashes the reported source in the browser environment", async () => {
    const meta = await reportMeta(input({ workspace: { code: "abc", stdin: "", sourceName: "x.c", presetId: null, window: null } }), new Date("2026-01-02T03:04:05Z"));
    expect(meta).toMatchObject({ generatedAt: "2026-01-02T03:04:05.000Z", sourceName: "x.c", sourceSha256: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad" });
  });
});

describe("buildReport file names", () => {
  it("names recorded files by their editor buffer", () => {
    const base = input();
    const withRecordedNames = input({
      workspace: { ...base.workspace, sourceName: "prog.c" },
      audit: base.audit && { ...base.audit, result: auditResult({ errors: auditResult().errors.map((e) => ({ ...e, file: "target.c", stack: e.stack.map((f) => (f.is_user_code ? { ...f, file: "target.c" } : f)), aux: [{ text: "Block was alloc'd at", stack: e.stack.map((f) => (f.is_user_code ? { ...f, file: "target.c" } : f)) }] })), heap_sites: auditResult().heap_sites.map((s) => ({ ...s, file: "target.c" })) }) },
      profile: base.profile && { ...base.profile, result: profileResult({ lines: profileResult().lines.map((l) => ({ ...l, file: "target.c" })), functions: profileResult().functions.map((f) => (f.is_user ? { ...f, file: "target.c" } : f)) }) },
    });
    const report = buildReport(withRecordedNames, options(["audit", "profile"]), meta);
    expect(report.audit?.findings.map((f) => f.file)).toEqual(["prog.c", "prog.c"]);
    expect(report.audit?.sites.map((s) => s.file)).toEqual(["prog.c"]);
    const frames = report.audit?.findings.flatMap((f) => [...f.stack, ...f.aux.flatMap((a) => a.stack)]) ?? [];
    expect(frames.filter((fr) => fr.is_user_code).map((fr) => fr.file)).toEqual(Array(frames.filter((fr) => fr.is_user_code).length).fill("prog.c"));
    expect(frames.filter((fr) => !fr.is_user_code).every((fr) => fr.file === "")).toBe(true);
    expect(report.profile?.allLines.map((l) => l.file)).toEqual(["prog.c", "prog.c"]);
    expect(report.profile?.allFunctions.filter((f) => f.isUser).map((f) => f.file)).toEqual(["prog.c", "prog.c"]);
    expect(report.profile?.allFunctions.find((f) => !f.isUser)?.file).toBe("");
  });
});
