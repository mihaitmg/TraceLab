/**
 * A small, single-pass C token stream for editor overlays. It skips comments, string and
 * char literals and preprocessor directives, so braces and identifiers inside them never
 * reach a consumer, and it records 1-based positions for every token it keeps.
 */

export interface CToken {
  kind: "identifier" | "number" | "punct";
  text: string;
  /** 1-based line. */
  line: number;
  /** 1-based column of the token's first character. */
  column: number;
}

/** Keywords whose parenthesised header introduces a statement block: `if (…) {`. */
export const BLOCK_HEAD_KEYWORDS: ReadonlySet<string> = new Set(["if", "for", "while", "switch"]);
/** Keywords that a statement block can follow directly: `else {`, `do {`. */
export const BLOCK_PREFIX_KEYWORDS: ReadonlySet<string> = new Set(["else", "do"]);

const isDigit = (c: string | undefined): boolean => c !== undefined && c >= "0" && c <= "9";
const isIdentStart = (c: string | undefined): boolean => c !== undefined && /[A-Za-z_]/.test(c);
const isIdentPart = (c: string | undefined): boolean => c !== undefined && /\w/.test(c);
const isNumberPart = (c: string | undefined): boolean => c !== undefined && /[\w.']/.test(c);
const isBlank = (c: string): boolean => c === " " || c === "\t" || c === "\r" || c === "\f" || c === "\v";

export function lexC(code: string): CToken[] {
  const tokens: CToken[] = [];
  const n = code.length;
  let i = 0;
  let line = 1;
  let column = 1;
  let atLineStart = true;

  const step = (): void => {
    if (code[i] === "\n") {
      line += 1;
      column = 1;
      atLineStart = true;
    } else {
      column += 1;
    }
    i += 1;
  };
  const isContinuation = (): boolean => code[i] === "\\" && (code[i + 1] === "\n" || (code[i + 1] === "\r" && code[i + 2] === "\n"));
  /** Past the comment opened by the `/*` at `i`, across lines (keeps `atLineStart` from the `#` line). */
  const skipBlockComment = (): void => {
    const lineStart = atLineStart; // translation phase 3: the comment is one space
    step();
    step();
    while (i < n && !(code[i] === "*" && code[i + 1] === "/")) step();
    if (i < n) {
      step();
      step();
    }
    atLineStart = lineStart;
  };
  /** Past the literal opened by the quote at `i`; it ends at an unescaped newline, a CRLF continuation included. */
  const skipLiteral = (): void => {
    const quote = code[i];
    step();
    while (i < n && code[i] !== quote && code[i] !== "\n") {
      if (code[i] === "\\" && i + 1 < n) {
        step();
        if (code[i] === "\r" && code[i + 1] === "\n") step();
      }
      step();
    }
    if (code[i] === quote) step();
  };

  while (i < n) {
    const ch = code[i] ?? "";
    const next = code[i + 1];
    if (ch === "\n" || isBlank(ch)) {
      step();
      continue;
    }
    if (ch === "/" && next === "/") {
      while (i < n && code[i] !== "\n") step();
      continue;
    }
    if (ch === "/" && next === "*") {
      skipBlockComment();
      continue;
    }
    if (ch === "#" && atLineStart) {
      while (i < n && code[i] !== "\n") {
        if (isContinuation()) {
          while (code[i] !== "\n") step();
        } else if (code[i] === "/" && code[i + 1] === "/") {
          // A // comment ends the directive: nothing in it opens a block comment or literal.
          while (i < n && code[i] !== "\n") {
            if (isContinuation()) while (code[i] !== "\n") step();
            step();
          }
          continue;
        } else if (code[i] === "/" && code[i + 1] === "*") {
          skipBlockComment();
          continue;
        } else if (code[i] === '"' || code[i] === "'") {
          skipLiteral();
          continue;
        }
        step();
      }
      continue;
    }
    atLineStart = false;
    if (ch === '"' || ch === "'") {
      skipLiteral();
      continue;
    }
    const start = i;
    const startLine = line;
    const startColumn = column;
    if (isIdentStart(ch)) {
      while (isIdentPart(code[i])) step();
      tokens.push({ kind: "identifier", text: code.slice(start, i), line: startLine, column: startColumn });
      continue;
    }
    if (isDigit(ch) || (ch === "." && isDigit(next))) {
      const hex = ch === "0" && (next === "x" || next === "X");
      const exponent = hex ? /[pP]/ : /[eE]/;
      step();
      while (i < n) {
        const c = code[i] ?? "";
        const signedExponent = (c === "+" || c === "-") && exponent.test(code[i - 1] ?? "");
        if (!isNumberPart(c) && !signedExponent) break;
        step();
      }
      tokens.push({ kind: "number", text: code.slice(start, i), line: startLine, column: startColumn });
      continue;
    }
    if (ch === "-" && next === ">") {
      step();
      step();
      tokens.push({ kind: "punct", text: "->", line: startLine, column: startColumn });
      continue;
    }
    step();
    tokens.push({ kind: "punct", text: ch, line: startLine, column: startColumn });
  }
  return tokens;
}

export function tokensOnLine(tokens: readonly CToken[], line: number): CToken[] {
  return tokens.filter((t) => t.line === line);
}
