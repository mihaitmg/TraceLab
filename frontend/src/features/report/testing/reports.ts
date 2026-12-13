/** Complete `ReportData` fixtures for the formatter tests: a normal report and a hostile one. */
import { buildReport, type ReportData, type ReportInput, type ReportMeta } from "../model/buildReport";
import type { AppendixId, SectionId } from "../model/reportTypes";
import { auditResult, diagnostic, fnCost, frameOf, heapStats, lineCost, profileResult, snapshot } from "./fixtures";

export const REPORT_CODE = "#include <stdlib.h>\nint work(int x) {\n  return x * 2;\n}\nint main(void) {\n  int *p = malloc(40);\n  p[10] = work(1);\n  return 0;\n}\n";

/** Every string a formatter must neutralise: HTML, LaTeX, Markdown, CSV and spreadsheet syntax. */
export const HOSTILE = '</script><img src=x onerror=alert(1)> \\end{lstlisting} 100% & $x_{1}^#~ ``` | "a,b\nc" =SUM(A1) é';
const HOSTILE_CODE = `int main(void) {\n  /* ${HOSTILE} */\n  return 0;\n}\n`;

export const META: ReportMeta = {
  generatedAt: "2026-12-13T10:00:00.000Z",
  tracelabVersion: "0.1.0",
  sourceSha256: "5f".repeat(32),
  compileFlags: ["-g3", "-O0", "-fno-inline", "-fno-omit-frame-pointer", "-no-pie", "-Wall"],
  sourceName: "main.c",
  demo: false,
};

const ALL_SECTIONS: SectionId[] = ["source", "trace", "audit", "profile"];

export function reportInput(code = REPORT_CODE): ReportInput {
  return {
    workspace: { code, stdin: "", sourceName: "main.c", presetId: null, window: null },
    trace: {
      frames: [
        snapshot(1, 6, { heap: heapStats({ live_bytes: 40, peak_bytes: 40, total_allocs: 1, total_allocated_bytes: 40, live_blocks: 1 }), stdout_delta: "start\n" }),
        snapshot(2, 7, { heap: heapStats({ live_bytes: 40, peak_bytes: 40, total_allocs: 1, total_allocated_bytes: 40, live_blocks: 1 }), call_stack: ["main"] }),
        snapshot(3, 3, { heap: heapStats({ live_bytes: 40, peak_bytes: 40, total_allocs: 1, total_allocated_bytes: 40, live_blocks: 1 }), call_stack: ["work", "main"] }),
        snapshot(4, 8, { heap: heapStats({ live_bytes: 40, peak_bytes: 40, leaked_bytes: 40, leaked_blocks: 1, total_allocs: 1, total_allocated_bytes: 40, live_blocks: 1 }) }),
      ],
      terminal: { event: "completed", total_steps: 4, exit_code: 0, signal: null, stdout_delta: null, heap_exit: null, window: null },
      request: { action: "start", code, stdin: null, trace_mode: "into" },
      partial: null,
    },
    audit: { result: auditResult({ stdout: "start\n", log: "==9== Memcheck, a memory error detector\n" }), source: { code, stdin: "" }, durationMs: 900 },
    profile: { result: profileResult(), source: { code, stdin: "", simulateCache: true, bindNow: true }, durationMs: 1500 },
    demo: false,
  };
}

export function fullReport(appendices: AppendixId[] = ["fullTables", "stackTraces", "rawLogs"], sections: SectionId[] = ALL_SECTIONS): ReportData {
  return buildReport(reportInput(), { sections: new Set(sections), appendices: new Set(appendices) }, META);
}

/** Hostile text in the source, stdout, symbols, findings and logs. */
export function hostileReport(): ReportData {
  const input = reportInput(HOSTILE_CODE);
  if (input.trace) input.trace.frames = [snapshot(1, 2, { stdout_delta: HOSTILE, heap: heapStats({ live_bytes: 8, peak_bytes: 8 }) })];
  if (input.audit) {
    input.audit.result = auditResult({
      stdout: HOSTILE,
      stderr: HOSTILE,
      log: `==1== ${HOSTILE}`,
      errors: [diagnostic({ what: HOSTILE, function: HOSTILE, line: 2, stack: [frameOf(HOSTILE, 2)] })],
      heap_sites: [{ file: "main.c", line: 2, function: HOSTILE, callees: [HOSTILE], cur_bytes: 0, cur_blocks: 0, total_bytes: 8, total_blocks: 1, freed_bytes: 8, freed_blocks: 1 }],
    });
  }
  if (input.profile) {
    input.profile.result = profileResult({ functions: [fnCost(HOSTILE, 600), fnCost("=cmd|' /C calc'!A0", 400, { is_user: false })], lines: [lineCost(2, HOSTILE, 600)] });
  }
  return buildReport(input, { sections: new Set(ALL_SECTIONS), appendices: new Set(["fullTables", "stackTraces", "rawLogs"]) }, { ...META, sourceName: "evil<b>.c" });
}
