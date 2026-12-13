/**
 * Escaping for every export format. Program text (source, stdout, symbol names, Valgrind
 * messages) is untrusted: each formatter passes all of it through the escaper of its
 * format, and none of these functions ever lets markup or a command through.
 */

const HTML: Readonly<Record<string, string>> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => HTML[c] ?? c);
}

const LATEX: Readonly<Record<string, string>> = {
  "\\": "\\textbackslash{}",
  "{": "\\{",
  "}": "\\}",
  $: "\\$",
  "&": "\\&",
  "#": "\\#",
  "^": "\\^{}",
  _: "\\_",
  "%": "\\%",
  "~": "\\textasciitilde{}",
  // A row of a table must not start with `[`: `\\` would read it as `\\[<dimen>]`.
  "[": "{[}",
  "]": "{]}",
  // Typography the report itself writes, in commands every T1 font has.
  "—": "---",
  "–": "--",
  "·": "\\textperiodcentered{}",
  "…": "\\ldots{}",
  "→": "$\\rightarrow$",
  "×": "$\\times$",
};

/** `[U+00E9]`: a code point pdflatex prints with any font, instead of a glyph it may lack. */
export function codePoint(char: string): string {
  return `[U+${(char.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, "0")}]`;
}

const NON_ASCII = /[^\t\n\r -~]/gu;

/** Text for LaTeX body and table cells (one pass, so an escape is never escaped again). */
export function escapeLatex(text: string): string {
  return text.replace(/[\\{}$&#^_%~[\]]|[^\t\n\r -~]/gu, (c) => LATEX[c] ?? codePoint(c));
}

const LISTING_DELIMS: readonly [string, string][] = [
  ["(*@", "@*)"],
  ["(*!", "!*)"],
  ["(*|", "|*)"],
  ["(*;", ";*)"],
];

/** An `escapeinside` delimiter pair that occurs nowhere in `code`. */
export function latexListingDelims(code: string): [open: string, close: string] {
  for (const [open, close] of LISTING_DELIMS) if (!code.includes(open) && !code.includes(close)) return [open, close];
  for (let n = 2; ; n++) {
    const open = `(*${"@".repeat(n)}`;
    const close = `${"@".repeat(n)}*)`;
    if (!code.includes(open) && !code.includes(close)) return [open, close];
  }
}

/**
 * Source for a `lstlisting` body: a literal `\end{lstlisting}` is split by an empty
 * escape (it would end the listing and run the rest as LaTeX), and non-ASCII code points
 * are written as `[U+XXXX]` (listings cannot typeset UTF-8 under pdflatex).
 */
export function latexListingBody(code: string, [open, close]: [string, string]): string {
  return code.replace(NON_ASCII, codePoint).replaceAll("\\end{lstlisting}", `\\end${open}${close}{lstlisting}`);
}

const MD_SPECIAL = /[\\`*_[\]|#~]/g;
const MD_ENTITY: Readonly<Record<string, string>> = { "&": "&amp;", "<": "&lt;", ">": "&gt;" };

/** Inline Markdown: no emphasis, strikethrough, raw HTML or autolinks from program text. */
function escapeMarkdownInline(text: string): string {
  return text
    .replace(/[&<>]/g, (c) => MD_ENTITY[c] ?? c)
    .replace(MD_SPECIAL, (c) => `\\${c}`)
    .replace(/:\/\//g, ":\\/\\/")
    .replace(/\b(www)\./gi, "$1\\.");
}

/** Prose for Markdown: inline escapes, and no block syntax (lists, setext underlines) at a line start. */
export function escapeMarkdownText(text: string): string {
  return escapeMarkdownInline(text)
    .replace(/^([ \t]*)([-+=])/gm, "$1\\$2")
    .replace(/^([ \t]*\d+)([.)])/gm, "$1\\$2");
}

/** A GFM table cell: one line, no column breaks. */
export function escapeMarkdownCell(text: string): string {
  return escapeMarkdownInline(text).replace(/\r\n?|\n/g, "<br>");
}

/** A backtick fence longer than any backtick run inside `content` (at least three). */
export function markdownFence(content: string): string {
  let longest = 0;
  for (const run of content.matchAll(/`+/g)) longest = Math.max(longest, run[0].length);
  return "`".repeat(Math.max(3, longest + 1));
}

/**
 * One RFC 4180 CSV cell. Text cells that a spreadsheet would run as a formula (leading
 * `=`, `+`, `-`, `@`, tab or CR) get a `'` prefix; numeric columns are never touched.
 */
export function csvCell(value: string | number | null, numeric: boolean): string {
  if (value === null) return "";
  let text = typeof value === "number" ? (Number.isFinite(value) ? String(value) : "") : value;
  if (!numeric && /^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}
