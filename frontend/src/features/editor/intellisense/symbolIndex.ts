/**
 * The per-file C symbol index: directives, aggregates, enums, typedefs, functions and every
 * variable with its lexical scope. Built from `lexC` tokens, `braceSpans` and the declaration
 * parser; tolerant of code that is mid-edit, and it never throws.
 */

import { scanDirectives } from "../../../lib/cDirectives";
import { lexC, type CToken } from "../../../lib/cLexer";
import { braceSpans, type BraceSpan } from "../codeBlocks";
import { parseDeclaration, type ParseContext, type ParsedDeclaration } from "./declarations";
import { CLOSE, OPEN, type Tokens } from "./tokenScan";
import type { FunctionDecl, Pos, Span, SymbolIndex } from "./types";

const FILE_START: Pos = { line: 1, column: 1 };
const STATEMENT_END: ReadonlySet<string> = new Set([";", "{", "}"]);

const pos = (t: CToken): Pos => ({ line: t.line, column: t.column });
const spanOf = (span: BraceSpan): Span => ({ start: span.open, end: span.close });
const after = (span: BraceSpan, tokens: Tokens): number => (span.closeIndex === null ? tokens.length : span.closeIndex + 1);

/** Positions of the parameter names in the `( … )` that precedes the body brace at `open`. */
function parameterPositions(tokens: Tokens, open: number): Map<string, Pos> {
  const positions = new Map<string, Pos>();
  if (tokens[open - 1]?.text !== ")") return positions;
  let depth = 0;
  let first = open - 1;
  for (let k = open - 1; k >= 0; k -= 1) {
    const text = tokens[k]?.text;
    if (text === ")") depth += 1;
    else if (text === "(" && --depth === 0) {
      first = k;
      break;
    }
  }
  for (let k = first + 1; k < open - 1; k += 1) {
    const t = tokens[k];
    if (t?.kind === "identifier" && !positions.has(t.text)) positions.set(t.text, pos(t));
  }
  return positions;
}

class Indexer {
  readonly index: SymbolIndex;
  private readonly spans: BraceSpan[];
  private readonly spanByOpen: Map<number, BraceSpan>;
  private readonly functionByOpen = new Map<number, FunctionDecl>();
  private readonly ctx: ParseContext;

  constructor(file: string, code: string) {
    const tokens = lexC(code);
    const { includes, macros } = scanDirectives(code);
    this.index = { file, tokens, includes, macros, aggregates: [], enums: [], typedefs: [], functions: [], variables: [] };
    this.spans = braceSpans(tokens);
    this.spanByOpen = new Map(this.spans.map((span) => [span.openIndex, span]));
    this.ctx = { onAggregate: (decl) => this.index.aggregates.push(decl), onEnum: (decl) => this.index.enums.push(decl) };
  }

  private get tokens(): Tokens {
    return this.index.tokens;
  }

  run(): SymbolIndex {
    this.fileScope();
    this.spans.forEach((span, at) => {
      if (span.kind === "function") this.functionBody(span, at);
    });
    return this.index;
  }

  /** File scope: every token outside function bodies may start a declaration. */
  private fileScope(): void {
    const { tokens } = this;
    let k = 0;
    while (k < tokens.length) {
      const span = this.spanByOpen.get(k);
      if (span?.kind === "function") {
        k = after(span, tokens);
        continue;
      }
      const decl = parseDeclaration(tokens, k, this.ctx);
      if (!decl) {
        k += 1;
        continue;
      }
      const body = decl.opensBody ? this.spanByOpen.get(decl.end) : undefined;
      this.recordFileScope(decl, body);
      k = body ? after(body, tokens) : Math.max(decl.end, k + 1);
    }
  }

  private recordFileScope(decl: ParsedDeclaration, body: BraceSpan | undefined): void {
    const { index } = this;
    for (const d of decl.declarators) {
      if (decl.isTypedef) index.typedefs.push({ name: d.name, type: d.type, line: d.at.line });
      else if (d.function) {
        const fn: FunctionDecl = {
          name: d.name,
          returnType: d.type,
          params: d.function.params,
          variadic: d.function.variadic,
          line: d.at.line,
          body: body ? spanOf(body) : null,
        };
        index.functions.push(fn);
        if (body) this.functionByOpen.set(body.openIndex, fn);
      } else {
        index.variables.push({ name: d.name, type: d.type, kind: "global", at: d.at, scope: { start: FILE_START, end: null }, owner: null });
      }
    }
  }

  /** Parameters, then locals at statement starts and in `for (` headers. */
  private functionBody(span: BraceSpan, spanAt: number): void {
    const { tokens, index } = this;
    const fn = this.functionByOpen.get(span.openIndex);
    const owner = fn?.name ?? span.name;
    const bodyScope = spanOf(span);
    if (fn) {
      const positions = parameterPositions(tokens, span.openIndex);
      for (const p of fn.params) {
        if (p.name === null) continue;
        index.variables.push({ name: p.name, type: p.type, kind: "parameter", at: positions.get(p.name) ?? span.open, scope: bodyScope, owner });
      }
    }
    const end = span.closeIndex ?? tokens.length;
    let inner = spanAt + 1;
    while (inner < this.spans.length && (this.spans[inner]?.openIndex ?? Infinity) < end) inner += 1;
    const nested = this.spans.slice(spanAt, inner);
    let k = span.openIndex + 1;
    while (k < end) {
      if (tokens[k]?.text === "for" && tokens[k + 1]?.text === "(") {
        const decl = parseDeclaration(tokens, k + 2, this.ctx);
        if (decl) {
          this.recordLocals(decl, this.forScope(k + 1, end, nested), owner);
          k = Math.max(decl.end, k + 3);
          continue;
        }
      } else if (k === span.openIndex + 1 || STATEMENT_END.has(tokens[k - 1]?.text ?? "")) {
        const decl = parseDeclaration(tokens, k, this.ctx);
        if (decl) {
          this.recordLocals(decl, spanOf(this.innermost(k, nested) ?? span), owner);
          k = Math.max(decl.end, k + 1);
          continue;
        }
      }
      k += 1;
    }
  }

  private recordLocals(decl: ParsedDeclaration, scope: Span, owner: string | null): void {
    const { index } = this;
    for (const d of decl.declarators) {
      if (decl.isTypedef) index.typedefs.push({ name: d.name, type: d.type, line: d.at.line });
      else if (!d.function) index.variables.push({ name: d.name, type: d.type, kind: "local", at: d.at, scope, owner });
    }
  }

  /** The innermost function or block span containing token `k`. */
  private innermost(k: number, nested: readonly BraceSpan[]): BraceSpan | undefined {
    for (let s = nested.length - 1; s >= 0; s -= 1) {
      const span = nested[s];
      if (!span || span.openIndex >= k || span.kind === "aggregate") continue;
      if (span.closeIndex === null || span.closeIndex > k) return span;
    }
    return undefined;
  }

  /**
   * A `for` header variable lives from the `(` to the close of the loop body: its brace span,
   * or the first `;` at depth 0 after the header when the body has no braces.
   */
  private forScope(open: number, end: number, nested: readonly BraceSpan[]): Span {
    const { tokens } = this;
    const start = tokens[open] ? pos(tokens[open]) : FILE_START;
    const fallback: Span = { start, end: this.innermost(open, nested)?.close ?? null };
    let depth = 0;
    let close = -1;
    for (let k = open; k < end; k += 1) {
      const text = tokens[k]?.text;
      if (text === "{" || text === "}") break;
      if (text === "(") depth += 1;
      else if (text === ")" && --depth === 0) {
        close = k;
        break;
      }
    }
    if (close < 0) return fallback;
    const body = this.spanByOpen.get(close + 1);
    if (body) return { start, end: body.close };
    depth = 0;
    for (let k = close + 1; k < end; k += 1) {
      const t = tokens[k];
      if (!t) break;
      if (t.text === ";" && depth === 0) return { start, end: pos(t) };
      if (OPEN.has(t.text)) depth += 1;
      else if (CLOSE.has(t.text) && --depth < 0) return { start, end: pos(t) };
    }
    return fallback;
  }
}

export function indexSource(file: string, code: string): SymbolIndex {
  return new Indexer(file, code).run();
}

const cache = new Map<string, { code: string; index: SymbolIndex }>();

/** Memoized per file: returns the cached index while `code` is unchanged; never evicts other files. */
export function indexFor(file: string, code: string): SymbolIndex {
  const hit = cache.get(file);
  if (hit?.code === code) return hit.index;
  const index = indexSource(file, code);
  cache.set(file, { code, index });
  return index;
}
