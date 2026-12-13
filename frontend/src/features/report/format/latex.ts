/**
 * The report as a LaTeX article for pdflatex: booktabs tables (longtable in the
 * appendices), listings for code, and `\tl…` macros holding the headline figures so a
 * thesis or paper can cite them. Text goes through `escapeLatex`; listing bodies through
 * `latexListingBody`, with an `escapeinside` pair the document never contains.
 */
import type { ReportData } from "../model/buildReport";
import { type Block, reportBlocks, reportTitle } from "./blocks";
import { bytes, count, DASH, rate, type TableBlock } from "./blockTypes";
import { escapeLatex, latexListingBody, latexListingDelims } from "./escape";

const PREAMBLE = String.raw`\documentclass[10pt,a4paper]{article}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\usepackage[margin=18mm]{geometry}
\usepackage{array}
\usepackage{booktabs}
\usepackage{longtable}
\usepackage{listings}
\usepackage{xcolor}
\usepackage[hidelinks]{hyperref}
\definecolor{tlcodebg}{HTML}{F9FAFB}
\definecolor{tlnote}{HTML}{257DE0}
\definecolor{tlwarn}{HTML}{F47230}
\setlength{\parindent}{0pt}
\setlength{\parskip}{4pt}`;

/** Columns that hold prose or code and wrap instead of running off the page. */
const WIDE = new Set(["Message", "Detail", "Source", "Definition", "Meaning", "Via", "Function", "Reason"]);

function columnSpec(block: TableBlock): string {
  const wide = block.columns.filter((c) => c.align === "left" && WIDE.has(c.label));
  const share = wide.length > 0 ? Math.min(0.5, 0.7 / wide.length) : 0;
  return block.columns
    .map((c) => {
      if (c.align === "right") return "r";
      return WIDE.has(c.label) ? `>{\\raggedright\\arraybackslash}p{${share.toFixed(2)}\\linewidth}` : "l";
    })
    .join("");
}

/** One-line text: a blank line inside a cell, heading or macro would be a paragraph break. */
function inline(text: string): string {
  return escapeLatex(text.replace(/\s*[\r\n]+\s*/g, " "));
}

/** A table row; the leading `{}` stops the previous row's `\\\\` from reading `*` or `[` as its own. */
function row(cells: readonly string[]): string {
  return `{}${cells.map(inline).join(" & ")} \\\\`;
}

function tableTex(block: TableBlock, long = block.long === true): string {
  const head = row(block.columns.map((c) => c.label));
  const caption = block.caption ? `\\par\\noindent\\textbf{${inline(block.caption)}}\\par\n` : "";
  const size = block.columns.length > 4 ? "\\footnotesize" : "\\small";
  const body = block.rows.map(row).join("\n");
  if (long) {
    return `${caption}{${size}\n\\begin{longtable}{${columnSpec(block)}}\n\\toprule\n${head}\n\\midrule\n\\endhead\n${body}\n\\bottomrule\n\\end{longtable}}`;
  }
  return `${caption}{${size}\n\\noindent\\begin{tabular}{${columnSpec(block)}}\n\\toprule\n${head}\n\\midrule\n${body}\n\\bottomrule\n\\end{tabular}}\\par`;
}

function listing(text: string, delims: [string, string], options: string): string {
  return `\\begin{lstlisting}[${options}]\n${latexListingBody(text.replace(/\n$/, ""), delims)}\n\\end{lstlisting}`;
}

function blockTex(block: Block, delims: [string, string]): string {
  switch (block.kind) {
    case "heading": {
      const command = block.level === 3 ? "subsection" : "section";
      return `\\${command}{${inline(block.text)}}`;
    }
    case "paragraph":
      return `${escapeLatex(block.text)}\\par`;
    case "notice": {
      const color = block.tone === "warning" ? "tlwarn" : "tlnote";
      return `\\par\\noindent{\\color{${color}}\\rule[-2pt]{2pt}{10pt}}\\hspace{4pt}\\textbf{${inline(block.label)}:} ${inline(block.text)}\\par`;
    }
    case "facts": {
      const table: TableBlock = { kind: "table", caption: null, columns: [{ label: "Item", align: "left" }, { label: "Value", align: "left" }], rows: block.rows };
      const tex = `\\noindent\\begin{tabular}{>{\\raggedright\\arraybackslash}p{0.36\\linewidth}>{\\raggedright\\arraybackslash}p{0.58\\linewidth}}\n\\toprule\n${table.rows.map(row).join("\n")}\n\\bottomrule\n\\end{tabular}\\par`;
      return block.variant === "summary" ? `\\noindent\\fbox{\\parbox{\\dimexpr\\linewidth-2\\fboxsep-2\\fboxrule}{${tex}}}\\par` : tex;
    }
    case "table":
      return tableTex(block);
    case "code": {
      const title = block.caption ? `, title={${inline(block.caption)}}` : "";
      return listing(block.text, delims, block.language === "c" ? `language=C, numbers=left${title}` : `language={}, numbers=none${title}`);
    }
    case "figure":
      return `${escapeLatex(block.caption)}\\par\n${tableTex(block.data, false)}`;
  }
}

function macros(data: ReportData): string {
  const s = data.summary;
  const defs: [string, string][] = [
    ["tlExitStatus", s.exitStatus ?? DASH],
    ["tlMemcheckErrors", count(s.memcheckErrors)],
    ["tlLeakedBytes", bytes(s.leakedBytes)],
    ["tlLeakRecords", count(s.leakRecords)],
    ["tlPeakHeap", bytes(s.peakHeapBytes)],
    ["tlTotalIr", count(s.totalIr)],
    ["tlHotFunction", s.hotFunction ?? DASH],
    ["tlIOneMiss", rate(s.i1MissRate)],
    ["tlDOneMiss", rate(s.d1MissRate)],
    ["tlLLMiss", rate(s.llMissRate)],
    ["tlSourceHash", data.meta.sourceSha256],
  ];
  return defs.map(([name, value]) => `\\newcommand{\\${name}}{${inline(value)}}`).join("\n");
}

export function renderLatex(data: ReportData): string {
  const blocks = reportBlocks(data);
  // One delimiter pair for the whole document, absent from every listing in it.
  const delims = latexListingDelims(blocks.map((b) => (b.kind === "code" ? b.text : "")).join("\n"));
  const lstset = `\\lstset{basicstyle=\\ttfamily\\footnotesize, numberstyle=\\tiny\\color{gray}, breaklines=true, columns=fullflexible, keepspaces=true, showstringspaces=false, upquote=true, backgroundcolor=\\color{tlcodebg}, frame=single, rulecolor=\\color{lightgray}, escapeinside={${delims[0]}}{${delims[1]}}}`;
  const body = blocks.map((block) => blockTex(block, delims)).join("\n\n");
  return `${PREAMBLE}
${lstset}
% Headline figures, citable as \\tlTotalIr and so on.
% \\tlIOneMiss, \\tlDOneMiss and \\tlLLMiss are Simulated cache miss rates (Callgrind), not measured ones.
${macros(data)}

\\title{${escapeLatex(reportTitle(data))}}
\\author{TraceLab ${escapeLatex(data.meta.tracelabVersion)}}
\\date{${escapeLatex(data.meta.generatedAt)}}

\\begin{document}
\\maketitle

${body}

\\end{document}
`;
}
