/**
 * Function bodies and statement blocks of a C source, found from the token stream alone.
 * Braces that do not open code (initializers, compound literals, struct / enum / union
 * bodies, anything at file scope that is not a function body) never produce a block.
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

interface OpenBrace {
  kind: CodeBlock["kind"] | "aggregate";
  name: string | null;
  headerLine: number;
  openLine: number;
  order: number;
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

function classify(tokens: readonly CToken[], index: number, parens: Map<number, number>, enclosing: OpenBrace | undefined): OpenBrace {
  const brace = tokens[index];
  const line = brace?.line ?? 0;
  const aggregate: OpenBrace = { kind: "aggregate", name: null, headerLine: line, openLine: line, order: index };
  if (enclosing?.kind === "aggregate") return aggregate;
  const previous = tokens[index - 1];
  const open = parens.get(index - 1);
  const head = open === undefined ? undefined : tokens[open - 1];
  if (enclosing === undefined) {
    if (previous?.text !== ")" || open === undefined) return aggregate;
    const named = head?.kind === "identifier" ? head : undefined;
    return { kind: "function", name: named?.text ?? null, headerLine: named?.line ?? tokens[open]?.line ?? line, openLine: line, order: index };
  }
  if (previous?.text === ")") {
    if (head === undefined || !BLOCK_HEAD_KEYWORDS.has(head.text)) return aggregate;
    return { kind: "block", name: null, headerLine: head.line, openLine: line, order: index };
  }
  if (previous !== undefined && BLOCK_PREFIX_KEYWORDS.has(previous.text)) {
    return { kind: "block", name: null, headerLine: previous.line, openLine: line, order: index };
  }
  if (previous !== undefined && [";", "{", "}", ":"].includes(previous.text)) {
    return { kind: "block", name: null, headerLine: line, openLine: line, order: index };
  }
  return aggregate;
}

/** Closed function bodies and statement blocks, by opening position (outer before inner). */
export function codeBlocks(tokens: readonly CToken[]): CodeBlock[] {
  const parens = matchingParens(tokens);
  const stack: OpenBrace[] = [];
  const closed: (CodeBlock & { order: number })[] = [];
  tokens.forEach((token, index) => {
    if (token.text === "{") {
      stack.push(classify(tokens, index, parens, stack.at(-1)));
    } else if (token.text === "}") {
      const open = stack.pop();
      if (open === undefined || open.kind === "aggregate") return;
      closed.push({ kind: open.kind, name: open.name, headerLine: open.headerLine, openLine: open.openLine, closeLine: token.line, order: open.order });
    }
  });
  return closed.sort((a, b) => a.order - b.order).map(({ order: _order, ...block }) => block);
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
