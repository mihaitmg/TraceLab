/** The report as GitHub-flavoured Markdown: the same blocks as the HTML, figures as tables. */
import type { ReportData } from "../model/buildReport";
import { type Block, reportBlocks, reportTitle } from "./blocks";
import type { TableBlock } from "./blockTypes";
import { escapeMarkdownCell, escapeMarkdownText, markdownFence } from "./escape";

function tableMd(block: TableBlock): string {
  const head = `| ${block.columns.map((c) => escapeMarkdownCell(c.label)).join(" | ")} |`;
  const rule = `| ${block.columns.map((c) => (c.align === "right" ? "---:" : "---")).join(" | ")} |`;
  const rows = block.rows.map((row) => `| ${row.map(escapeMarkdownCell).join(" | ")} |`);
  return [...(block.caption ? [`**${escapeMarkdownText(block.caption)}**`, ""] : []), head, rule, ...rows].join("\n");
}

function blockMd(block: Block): string {
  switch (block.kind) {
    case "heading":
      return `${"#".repeat(block.level)} ${escapeMarkdownText(block.text.replace(/\s*[\r\n]+\s*/g, " "))}`;
    case "paragraph":
      return escapeMarkdownText(block.text);
    case "notice":
      return `> **${escapeMarkdownText(block.label)}:** ${escapeMarkdownText(block.text).replace(/\n/g, "\n> ")}`;
    case "facts":
      return tableMd({ kind: "table", caption: null, columns: [{ label: "Item", align: "left" }, { label: "Value", align: "left" }], rows: block.rows });
    case "table":
      return tableMd(block);
    case "code": {
      const fence = markdownFence(block.text);
      const caption = block.caption ? `**${escapeMarkdownText(block.caption)}**\n\n` : "";
      return `${caption}${fence}${block.language === "c" ? "c" : "text"}\n${block.text.replace(/\n$/, "")}\n${fence}`;
    }
    case "figure":
      return `*${escapeMarkdownText(block.caption)}*\n\n${tableMd(block.data)}`;
  }
}

export function renderMarkdown(data: ReportData): string {
  const header = [`# ${escapeMarkdownText(reportTitle(data))}`, `Generated ${escapeMarkdownText(data.meta.generatedAt)} · TraceLab ${escapeMarkdownText(data.meta.tracelabVersion)}`];
  return `${[...header, ...reportBlocks(data).map(blockMd)].join("\n\n")}\n`;
}
