import { describe, expect, it } from "vitest";
import { auditResult, diagnostic, frameOf } from "../testing/fixtures";
import { auditSection } from "./auditAnalytics";

describe("auditSection", () => {
  it("counts errors by occurrence, groups them by kind and keeps the leaks", () => {
    const section = auditSection(auditResult());
    expect(section.errorCount).toBe(3);
    expect(section.lostBytes).toBe(40);
    expect(section.byKind).toEqual([
      { kind: "InvalidRead", label: "Invalid read", records: 1, occurrences: 3 },
      { kind: "Leak_DefinitelyLost", label: "Definitely lost", records: 1, occurrences: 1 },
    ]);
    expect(section.leaks.find((l) => l.key === "definitely")?.bytes).toBe(40);
    expect(section.sites).toHaveLength(1);
    expect(section.partial).toBeNull();
    expect(section.exit).toBe("exit code 0");
  });

  it("locates each finding at its user line and keeps the whole stack", () => {
    const leak = auditSection(auditResult()).findings[1];
    expect(leak).toMatchObject({ kind: "Leak_DefinitelyLost", file: "main.c", line: 4, function: "main", bytesLeaked: 40 });
    expect(leak?.stack.map((f) => f.fn)).toEqual(["malloc", "main"]);
  });

  it("falls back to the first user frame when the record names no line", () => {
    const section = auditSection(auditResult({ errors: [diagnostic({ file: "", line: 0, function: "", stack: [frameOf("strlen", 0, false), frameOf("count", 12)] })] }));
    expect(section.findings[0]).toMatchObject({ line: 12, function: "count" });
  });

  it("labels an audit whose report was cut off as partial", () => {
    expect(auditSection(auditResult({ detail: "The Memcheck report was cut off; only the diagnostics read are shown." })).partial).toBe("The Memcheck report was cut off; only the diagnostics read are shown.");
  });

  it("labels a timed-out audit as partial", () => {
    expect(auditSection(auditResult({ status: "timeout", exit_code: null, signal: "SIGKILL" })).partial).toBeTruthy();
    expect(auditSection(auditResult({ signal: "SIGSEGV", exit_code: null })).exit).toBe("killed by SIGSEGV");
  });
});
