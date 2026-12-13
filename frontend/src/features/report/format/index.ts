/** One entry point from a chosen format to the file the browser saves (or prints). */
import type { ReportData } from "../model/buildReport";
import type { ExportFormat } from "../model/reportTypes";
import { renderCsvZip } from "./csv";
import { renderHtml } from "./html";
import { type RawResults, renderJson } from "./json";
import { renderLatex } from "./latex";
import { renderMarkdown } from "./markdown";
import { renderSarif } from "./sarif";

export interface ReportFile {
  name: string;
  mime: string;
  body: string | Uint8Array<ArrayBuffer>;
}

/** `tracelab-report-<source stem>-<YYYYMMDD-HHMMSS UTC>.<ext>`, safe on every file system. */
export function reportFileName(data: ReportData, ext: string): string {
  const base = data.meta.sourceName.split(/[\\/]/).at(-1) ?? "";
  const stem = base.replace(/\.[^.]*$/, "").replace(/[^A-Za-z0-9._-]/g, "_").replace(/^[.]+/, "") || "source";
  const stamp = data.meta.generatedAt.replace(/\.\d+Z$/, "").replace(/[-:]/g, "").replace("T", "-");
  return `tracelab-report-${stem}-${stamp}.${ext}`;
}

export function renderReport(format: ExportFormat, data: ReportData, raw: RawResults): ReportFile {
  switch (format) {
    case "pdf":
    case "html":
      return { name: reportFileName(data, "html"), mime: "text/html;charset=utf-8", body: renderHtml(data) };
    case "latex":
      return { name: reportFileName(data, "tex"), mime: "application/x-tex;charset=utf-8", body: renderLatex(data) };
    case "markdown":
      return { name: reportFileName(data, "md"), mime: "text/markdown;charset=utf-8", body: renderMarkdown(data) };
    case "csv":
      return { name: reportFileName(data, "csv.zip"), mime: "application/zip", body: renderCsvZip(data) };
    case "json":
      return { name: reportFileName(data, "json"), mime: "application/json", body: renderJson(data, raw) };
    case "sarif":
      return { name: reportFileName(data, "sarif.json"), mime: "application/sarif+json", body: renderSarif(data) };
  }
}

export type { RawResults } from "./json";
