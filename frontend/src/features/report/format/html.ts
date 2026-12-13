/**
 * The standalone HTML report, also the document the PDF export prints. Inline styles
 * only, no script, and a Content-Security-Policy that forbids loading anything, so the
 * file is inert wherever it is opened. Every piece of text goes through `escapeHtml`.
 */
import type { ReportData } from "../model/buildReport";
import { type Block, reportBlocks, reportTitle } from "./blocks";
import type { TableBlock } from "./blockTypes";
import { escapeHtml } from "./escape";
import { costBarSvg, heapChartSvg } from "./svgCharts";

const STYLE = `
@page { size: A4; margin: 18mm 16mm; }
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0 auto; max-width: 190mm; padding: 24px; font: 10.5pt/1.45 system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; color: #1f2937; background: #fff; }
h1 { font-size: 20pt; margin: 0 0 4px; }
h2 { font-size: 14pt; margin: 28px 0 8px; padding-bottom: 4px; border-bottom: 1px solid #d1d5db; break-after: avoid; }
h3 { font-size: 11.5pt; margin: 18px 0 6px; break-after: avoid; }
p { margin: 6px 0; }
.subtitle { color: #6b7280; margin-bottom: 16px; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 12px; font-size: 9.5pt; break-inside: auto; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
caption { caption-side: top; text-align: left; font-weight: 600; padding-bottom: 4px; }
th, td { padding: 3px 6px; border-bottom: 1px solid #e5e7eb; vertical-align: top; text-align: left; overflow-wrap: anywhere; }
th { border-bottom: 1.5px solid #9ca3af; font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
table.facts th { width: 38%; font-weight: 500; color: #4b5563; border-bottom: 1px solid #e5e7eb; }
.summary { border: 1.5px solid #1f2937; border-radius: 6px; padding: 8px 12px; break-inside: avoid; }
.summary table { margin: 0; }
.notice { border-left: 4px solid #257de0; background: #f3f6fb; padding: 6px 10px; margin: 8px 0; break-inside: avoid; }
.notice.warning { border-left-color: #f47230; background: #fdf4ee; }
.notice strong { margin-right: 6px; }
figure { margin: 10px 0 14px; break-inside: avoid; }
figcaption { color: #4b5563; font-size: 9pt; margin-top: 4px; }
pre { font: 8.5pt/1.4 ui-monospace, "SFMono-Regular", Menlo, Consolas, "Liberation Mono", monospace; background: #f9fafb; border: 1px solid #e5e7eb; border-radius: 4px; padding: 8px; white-space: pre-wrap; overflow-wrap: anywhere; margin: 6px 0 12px; }
pre .ln { display: inline-block; width: 3.5em; color: #9ca3af; user-select: none; text-align: right; padding-right: 1em; }
.code-caption { font-weight: 600; margin: 8px 0 2px; }
@media print { body { padding: 0; max-width: none; } h2 { break-before: auto; } a { color: inherit; text-decoration: none; } }
`;

const CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:";

function tableHtml(block: TableBlock, className = ""): string {
  const cls = (align: string) => (align === "right" ? ' class="num"' : "");
  const head = block.columns.map((c) => `<th${cls(c.align)}>${escapeHtml(c.label)}</th>`).join("");
  const body = block.rows
    .map((row) => `<tr>${row.map((cell, i) => `<td${cls(block.columns[i]?.align ?? "left")}>${escapeHtml(cell)}</td>`).join("")}</tr>`)
    .join("");
  const caption = block.caption ? `<caption>${escapeHtml(block.caption)}</caption>` : "";
  return `<table${className ? ` class="${className}"` : ""}>${caption}<thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function codeHtml(text: string, lineNumbers: boolean): string {
  const lines = text.replace(/\n$/, "").split("\n");
  const body = lines.map((line, i) => (lineNumbers ? `<span class="ln">${String(i + 1)}</span>` : "") + escapeHtml(line)).join("\n");
  return `<pre><code>${body}</code></pre>`;
}

function blockHtml(block: Block, data: ReportData): string {
  switch (block.kind) {
    case "heading":
      return `<h${String(block.level)}>${escapeHtml(block.text)}</h${String(block.level)}>`;
    case "paragraph":
      return `<p>${escapeHtml(block.text)}</p>`;
    case "notice":
      return `<div class="notice ${block.tone}"><strong>${escapeHtml(block.label)}</strong>${escapeHtml(block.text)}</div>`;
    case "facts": {
      const rows = block.rows.map(([k, v]) => `<tr><th scope="row">${escapeHtml(k)}</th><td>${escapeHtml(v)}</td></tr>`).join("");
      const facts = `<table class="facts"><tbody>${rows}</tbody></table>`;
      return block.variant === "summary" ? `<div class="summary">${facts}</div>` : facts;
    }
    case "table":
      return tableHtml(block);
    case "code":
      return `${block.caption ? `<div class="code-caption">${escapeHtml(block.caption)}</div>` : ""}${codeHtml(block.text, block.lineNumbers)}`;
    case "figure": {
      const svg = block.figure === "heap" ? (data.trace ? heapChartSvg(data.trace.heap) : "") : data.profile ? costBarSvg(data.profile.userShare) : "";
      return `<figure>${svg}<figcaption>${escapeHtml(block.caption)}</figcaption></figure>`;
    }
  }
}

export function renderHtml(data: ReportData): string {
  const title = reportTitle(data);
  const body = reportBlocks(data)
    .map((block) => blockHtml(block, data))
    .join("\n");
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${CSP}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="TraceLab ${escapeHtml(data.meta.tracelabVersion)}">
<title>${escapeHtml(title)}</title>
<style>${STYLE}</style>
</head>
<body>
<h1>${escapeHtml(title)}</h1>
<div class="subtitle">Generated ${escapeHtml(data.meta.generatedAt)} · TraceLab ${escapeHtml(data.meta.tracelabVersion)}</div>
${body}
</body>
</html>
`;
}
