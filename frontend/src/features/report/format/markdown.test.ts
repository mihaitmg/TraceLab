import { describe, expect, it } from "vitest";
import { SCHEMA_VERSION } from "../../../api/contracts";
import { auditResult } from "../testing/fixtures";
import { fullReport, HOSTILE, hostileReport } from "../testing/reports";
import { HEADINGS } from "./blockTypes";
import { renderJson } from "./json";
import { renderMarkdown } from "./markdown";

function tableAfter(md: string, caption: string): string[] {
  const lines = md.split("\n");
  const start = lines.indexOf(`**${caption}**`);
  const rows: string[] = [];
  for (let i = start + 2; i < lines.length && lines[i]?.startsWith("|"); i++) rows.push(lines[i] ?? "");
  return rows;
}

describe("renderMarkdown", () => {
  const md = renderMarkdown(fullReport());

  it("uses GFM headings, tables and a fenced C listing", () => {
    expect(md.startsWith("# TraceLab analysis report")).toBe(true);
    expect(md).toContain(`## ${HEADINGS.audit}`);
    expect(md).toContain("```c\n#include <stdlib.h>");
    // Header, delimiter and one row per leak category.
    expect(tableAfter(md, "Leak breakdown")).toHaveLength(4 + 2);
    expect(md).toContain("| ---: |");
  });

  it("labels miss rates Simulated and notices as blockquotes", () => {
    expect(md).toContain("I1 miss rate (Simulated)");
    expect(md).toMatch(/^> \*\*Simulated:\*\*/m);
  });

  it("escapes hostile program text", () => {
    const hostile = renderMarkdown(hostileReport());
    // Fenced code is shown verbatim by every renderer; everything else must be escaped.
    const prose = hostile.replace(/^(`{3,})[a-z]*\n[\s\S]*?\n\1$/gm, "");
    expect(prose).not.toContain("<img");
    expect(prose).toContain("&lt;img");
    expect(prose).not.toMatch(/[^\\]\| "a,b/);
    // The source contains ``` so its fence is longer.
    expect(hostile).toContain("````c\n");
  });
});

describe("renderJson", () => {
  it("is a lossless, versioned bundle without trace frames", () => {
    const data = fullReport();
    const raw = { audit: auditResult() };
    const parsed = JSON.parse(renderJson(data, raw)) as Record<string, unknown>;
    expect(parsed.format).toBe("tracelab.report");
    expect(parsed.report_version).toBe(1);
    expect(parsed.schema_version).toBe(SCHEMA_VERSION);
    expect(parsed.summary).toEqual(data.summary);
    expect(parsed.options).toEqual({ sections: ["source", "trace", "audit", "profile"], appendices: ["fullTables", "stackTraces", "rawLogs"] });
    expect((parsed.raw as { audit: unknown }).audit).toEqual(raw.audit);
    expect(JSON.stringify(parsed)).not.toContain('"frames"');
  });

  it("keeps hostile text as data", () => {
    const parsed = JSON.parse(renderJson(hostileReport(), {})) as { source: { code: string } };
    expect(parsed.source.code).toContain(HOSTILE);
  });
});

describe("renderMarkdown headings", () => {
  it("keeps a heading on one line", () => {
    const data = fullReport();
    if (data.audit?.findings[0]) data.audit.findings[0] = { ...data.audit.findings[0], label: "Invalid read\n# injected" };
    expect(renderMarkdown(data)).not.toMatch(/^# injected/m);
  });
});
