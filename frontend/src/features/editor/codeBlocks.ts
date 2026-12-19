/**
 * Brace spans of a C source, found from the token stream alone. `braceSpans` reports every
 * pair, classified as a function body, a statement block or an aggregate (initializers,
 * compound literals, struct / enum / union bodies, anything at file scope that is not a
 * function body); `codeBlocks` keeps only the closed function bodies and statement blocks.
 */
import { BLOCK_HEAD_KEYWORDS, BLOCK_PREFIX_KEYWORDS, type CToken } from "../../lib/cLexer";

export interface CodeBlock {
  kind: "function" | "block";
  /** The function's name; `null` for statement blocks. */
  name: string | null;
  /** The line of the function name or of the block's keyword (`if`, `else`, …). */
  headerLine: number;
  openLine: number;
  closeLine: number;
}

export interface BraceSpan {
  kind: CodeBlock["kind"] | "aggregate";
  name: string | null;
  headerLine: number;
  open: Pick<CToken, "line" | "column">;
  /** `null` while the brace is still open at the end of input. */
  close: Pick<CToken, "line" | "column"> | null;
  openIndex: number;
  closeIndex: number | null;
}

/** For every `)` token index, the index of the `(` it closes. */
function matchingParens(tokens: readonly CToken[]): Map<number, number> {
  const opens: number[] = [];
  const matches = new Map<number, number>();
  tokens.forEach((token, index) => {
    if (token.text === "(") opens.push(index);
    else if (token.text === ")") {
      const open = opens.pop();
      if (open !== undefined) matches.set(index, open);
    }
  });
  return matches;
}

type Classification = Pick<BraceSpan, "kind" | "name" | "headerLine">;

function classify(tokens: readonly CToken[], index: number, parens: Map<number, number>, enclosing: BraceSpan | undefined): Classification {
  const line = tokens[index]?.line ?? 0;
  const aggregate: Classification = { kind: "aggregate", name: null, headerLine: line };
  if (enclosing?.kind === "aggregate") return aggregate;
  const previous = tokens[index - 1];
  const open = parens.get(index - 1);
  const head = open === undefined ? undefined : tokens[open - 1];
  if (enclosing === undefined) {
    if (previous?.text !== ")" || open === undefined) return aggregate;
    // A parameter list follows the function's name, or the `)` of `T (*name(params))(…)`;
    // any other `( … ) {` at file scope is a compound literal such as `(Node){ … }`.
    if (head?.kind === "identifier") return { kind: "function", name: head.text, headerLine: head.line };
    if (head?.text !== ")") return aggregate;
    return { kind: "function", name: null, headerLine: tokens[open]?.line ?? line };
  }
  if (previous?.text === ")") {
    if (head === undefined || !BLOCK_HEAD_KEYWORDS.has(head.text)) return aggregate;
    return { kind: "block", name: null, headerLine: head.line };
  }
  if (previous !== undefined && BLOCK_PREFIX_KEYWORDS.has(previous.text)) {
    return { kind: "block", name: null, headerLine: previous.line };
  }
  if (previous !== undefined && [";", "{", "}", ":"].includes(previous.text)) {
    return { kind: "block", name: null, headerLine: line };
  }
  return aggregate;
}

/** Every brace pair by opening position (outer before inner); braces still open at end of input have no close. */
export function braceSpans(tokens: readonly CToken[]): BraceSpan[] {
  const parens = matchingParens(tokens);
  const stack: BraceSpan[] = [];
  const spans: BraceSpan[] = [];
  tokens.forEach((token, index) => {
    if (token.text === "{") {
      const span: BraceSpan = {
        ...classify(tokens, index, parens, stack.at(-1)),
        open: { line: token.line, column: token.column },
        close: null,
        openIndex: index,
        closeIndex: null,
      };
      stack.push(span);
      spans.push(span);
    } else if (token.text === "}") {
      const span = stack.pop();
      if (span === undefined) return;
      span.close = { line: token.line, column: token.column };
      span.closeIndex = index;
    }
  });
  return spans;
}

/** Closed function bodies and statement blocks, by opening position (outer before inner). */
export function codeBlocks(tokens: readonly CToken[]): CodeBlock[] {
  const blocks: CodeBlock[] = [];
  for (const span of braceSpans(tokens)) {
    if (span.kind === "aggregate" || span.close === null) continue;
    blocks.push({ kind: span.kind, name: span.name, headerLine: span.headerLine, openLine: span.open.line, closeLine: span.close.line });
  }
  return blocks;
}

/** The innermost function whose header-to-closing-brace span contains `line`. */
export function functionAt(blocks: readonly CodeBlock[], line: number): CodeBlock | null {
  let found: CodeBlock | null = null;
  for (const block of blocks) {
    if (block.kind !== "function" || line < block.headerLine || line > block.closeLine) continue;
    if (found === null || block.headerLine >= found.headerLine) found = block;
  }
  return found;
}

export interface LineRange {
  startLine: number;
  endLine: number;
}

/**
 * Interior line ranges of the blocks with no recorded stop strictly between their braces.
 * A block needs at least one interior line; a range nested in another reported range is
 * merged into the outermost one.
 */
export function unreachedRanges(blocks: readonly CodeBlock[], stopLines: ReadonlySet<number>): LineRange[] {
  const ranges: LineRange[] = [];
  for (const block of blocks) {
    if (block.closeLine - block.openLine < 2) continue;
    const range = { startLine: block.openLine + 1, endLine: block.closeLine - 1 };
    if (ranges.some((outer) => outer.startLine <= range.startLine && range.endLine <= outer.endLine)) continue;
    let reached = false;
    for (const line of stopLines) {
      if (line >= range.startLine && line <= range.endLine) {
        reached = true;
        break;
      }
    }
    if (!reached) ranges.push(range);
  }
  return ranges.sort((a, b) => a.startLine - b.startLine);
}
