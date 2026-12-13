import { describe, expect, it } from "vitest";
import { buildReport } from "../model/buildReport";
import { profileResult } from "../testing/fixtures";
import { fullReport, hostileReport, META, reportInput } from "../testing/reports";
import { HEADINGS } from "./blockTypes";
import { renderHtml } from "./html";

describe("renderHtml", () => {
  const html = renderHtml(fullReport());

  it("is a standalone print document without scripts", () => {
    expect(html.startsWith("<!DOCTYPE html>")).toBe(true);
    expect(html).toContain("@page");
    expect(html).toContain("Content-Security-Policy");
    expect(html.toLowerCase()).not.toContain("<script");
  });

  it("contains every section in order", () => {
    const order = [HEADINGS.summary, HEADINGS.methodology, HEADINGS.source, HEADINGS.trace, HEADINGS.coverage, HEADINGS.audit, HEADINGS.profile, HEADINGS.fullTables, HEADINGS.stackTraces, HEADINGS.rawLogs];
    const positions = order.map((h) => html.indexOf(`>${h.replace("&", "&amp;")}<`));
    expect(positions.every((p) => p > 0)).toBe(true);
    expect([...positions].sort((a, b) => a - b)).toEqual(positions);
  });

  it("states the hash, the geometry and labels every miss rate Simulated", () => {
    expect(html).toContain(META.sourceSha256);
    expect(html).toContain("D1 48 KiB 12-way");
    expect(html).toContain(">48 KiB<");
    for (const level of ["I1", "D1", "LL"]) expect(html).toContain(`${level} miss rate (Simulated)`);
    expect(html).toContain("<svg");
    expect(html).toContain("Ir / call");
  });

  it("escapes hostile program text everywhere", () => {
    const hostile = renderHtml(hostileReport());
    expect(hostile).not.toContain("</script>");
    expect(hostile).not.toContain("<img");
    expect(hostile).not.toContain("<b>");
    expect(hostile).toContain("&lt;img src=x onerror=alert(1)&gt;");
  });

  it("hides call counts when the call graph is unreliable and says why", () => {
    const input = reportInput();
    if (input.profile) input.profile.result = profileResult({ call_graph_reliable: false });
    const doc = renderHtml(buildReport(input, { sections: new Set(["profile"]), appendices: new Set() }, META));
    expect(doc).not.toContain("Ir / call");
    expect(doc).toContain("call counts and inclusive costs are hidden");
  });

  it("leaves out appendices that were not chosen", () => {
    const doc = renderHtml(fullReport([]));
    expect(doc).not.toContain(HEADINGS.stackTraces);
    expect(doc).not.toContain(HEADINGS.rawLogs);
  });

  it("labels a partial trace with its reason", () => {
    const input = reportInput();
    if (input.trace) input.trace.partial = "StepLimitExceeded: Stopped after 4 steps.";
    const doc = renderHtml(buildReport(input, { sections: new Set(["trace"]), appendices: new Set() }, META));
    expect(doc).toContain(">Partial<");
    expect(doc).toContain("StepLimitExceeded: Stopped after 4 steps.");
  });
});
