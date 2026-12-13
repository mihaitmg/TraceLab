import { describe, expect, it } from "vitest";
import { fullReport } from "../testing/reports";
import { renderReport, reportFileName } from ".";

describe("renderReport", () => {
  const data = fullReport();

  it.each([
    ["pdf", ".html", "text/html"],
    ["html", ".html", "text/html"],
    ["latex", ".tex", "application/x-tex"],
    ["markdown", ".md", "text/markdown"],
    ["csv", ".csv.zip", "application/zip"],
    ["json", ".json", "application/json"],
    ["sarif", ".sarif.json", "application/sarif+json"],
  ] as const)("renders %s as %s", (format, ext, mime) => {
    const file = renderReport(format, data, {});
    expect(file.name.endsWith(ext)).toBe(true);
    expect(file.mime.startsWith(mime)).toBe(true);
    expect(file.body.length).toBeGreaterThan(0);
  });

  it("prints the same document the HTML export saves", () => {
    expect(renderReport("pdf", data, {}).body).toBe(renderReport("html", data, {}).body);
  });

  it("refuses SARIF without the memory audit", () => {
    expect(() => renderReport("sarif", fullReport([], ["source", "trace"]), {})).toThrow("SARIF needs the memory audit section");
  });
});

describe("reportFileName", () => {
  it("is built from the source stem and the generation time", () => {
    expect(reportFileName(fullReport(), "md")).toBe("tracelab-report-main-20261213-100000.md");
  });

  it("strips path and shell characters from the source name", () => {
    const data = fullReport();
    const hostile = { ...data, meta: { ...data.meta, sourceName: "../../etc/pa ss<wd>.c" } };
    expect(reportFileName(hostile, "html")).toBe("tracelab-report-pa_ss_wd_-20261213-100000.html");
  });
});
