/**
 * Member access at the caret: finds the receiver expression before `.` / `->`, types it
 * through variables, members, subscripts, dereferences, address-of and calls of known
 * functions, and lists the members the operator can reach.
 */

import type { CToken } from "../../../lib/cLexer";
import { C_KEYWORD_SET, TAG_KEYWORDS, TYPE_QUALIFIERS, TYPE_SPECIFIERS } from "./cLanguage";
import { libcSignature, libcSymbol } from "./libcCatalog";
import { aggregateFor, comparePos, resolveTypedefs, visibleVariables } from "./scope";
import type { MemberDecl, Pos, SymbolIndex, TypeRef } from "./types";

export interface MemberContext {
  op: "." | "->";
  members: readonly MemberDecl[];
  /** Column where the member prefix starts (the caret column when nothing is typed yet). */
  prefixColumn: number;
}

type Tokens = readonly CToken[];

const MAX_DEPTH = 64;
const OPENERS: Record<string, string> = { ")": "(", "]": "[", "}": "{" };

const isName = (t: CToken | undefined): t is CToken => t?.kind === "identifier" && !C_KEYWORD_SET.has(t.text);

/** Index after the last token that starts before `at` (tokens are in source order). */
function tokensBefore(tokens: Tokens, at: Pos): number {
  let lo = 0;
  let hi = tokens.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    const t = tokens[mid];
    if (t && comparePos(t, at) < 0) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** Index of the opener matching the closer at `close`, scanning backwards; -1 when unmatched. */
function matchBackward(tokens: Tokens, close: number): number {
  const stack: string[] = [];
  for (let k = close; k >= 0; k -= 1) {
    const text = tokens[k]?.text ?? "";
    const opener = OPENERS[text];
    if (opener !== undefined) stack.push(opener);
    else if (text === "(" || text === "[" || text === "{") {
      if (stack.pop() !== text) return -1;
      if (stack.length === 0) return k;
    }
  }
  return -1;
}

/** Start index of the postfix expression that ends just before `end`; null when brackets do not balance. */
function receiverStart(tokens: Tokens, end: number): number | null {
  let k = end - 1;
  while (k >= 0) {
    const t = tokens[k];
    if (!t) break;
    if (t.text === ")" || t.text === "]") {
      const open = matchBackward(tokens, k);
      if (open < 0) return null;
      k = open - 1;
      continue;
    }
    if (!isName(t)) break;
    k -= 1;
    const before = tokens[k]?.text;
    if (before !== "." && before !== "->") break;
    k -= 1;
  }
  return k + 1;
}

function stripLayer(type: TypeRef): TypeRef | null {
  if (type.arrays.length > 0) return { ...type, arrays: type.arrays.slice(1) };
  if (type.pointers > 0) return { ...type, pointers: type.pointers - 1 };
  return null;
}

function fitsOperator(type: TypeRef, op: "." | "->"): boolean {
  if (op === ".") return type.pointers === 0 && type.arrays.length === 0;
  return (type.pointers === 1 && type.arrays.length === 0) || (type.pointers === 0 && type.arrays.length === 1);
}

/** The members `op` reaches on `type`, or null when the operator does not fit or nothing resolves. */
function membersOf(type: TypeRef, op: "." | "->", index: SymbolIndex): readonly MemberDecl[] | null {
  const resolved = resolveTypedefs(type, index);
  if (!fitsOperator(resolved, op)) return null;
  return aggregateFor(resolved.base, index)?.members ?? null;
}

/** A small recursive-descent evaluator for receiver expressions; null on anything it cannot type. */
class ReceiverParser {
  private i = 0;
  private readonly tokens: Tokens;
  private readonly index: SymbolIndex;
  private readonly at: Pos;

  constructor(tokens: Tokens, index: SymbolIndex, at: Pos) {
    this.tokens = tokens;
    this.index = index;
    this.at = at;
  }

  parse(): TypeRef | null {
    const type = this.unary(0);
    return this.i === this.tokens.length ? type : null;
  }

  private peek(offset = 0): CToken | undefined {
    return this.tokens[this.i + offset];
  }

  private unary(depth: number): TypeRef | null {
    if (depth > MAX_DEPTH) return null;
    const op = this.peek()?.text;
    if (op === "*" || op === "&") {
      this.i += 1;
      const operand = this.unary(depth + 1);
      if (!operand) return null;
      if (op === "&") return { ...operand, pointers: operand.pointers + 1 };
      return stripLayer(resolveTypedefs(operand, this.index));
    }
    return this.postfix(depth);
  }

  private postfix(depth: number): TypeRef | null {
    let type = this.primary(depth);
    while (type) {
      const t = this.peek();
      if (t?.text === "[") {
        if (!this.skipGroup("[", "]")) return null;
        type = stripLayer(resolveTypedefs(type, this.index));
      } else if (t?.text === "." || t?.text === "->") {
        const name = this.peek(1);
        if (!isName(name)) return null;
        this.i += 2;
        type = membersOf(type, t.text, this.index)?.find((m) => m.name === name.text)?.type ?? null;
      } else break;
    }
    return type;
  }

  private primary(depth: number): TypeRef | null {
    const t = this.peek();
    if (!t) return null;
    if (t.text === "(") {
      if (this.isCast()) return null;
      this.i += 1;
      const inner = this.unary(depth + 1);
      if (this.peek()?.text !== ")") return null;
      this.i += 1;
      return inner;
    }
    if (!isName(t)) return null;
    this.i += 1;
    if (this.peek()?.text === "(") {
      if (!this.skipGroup("(", ")")) return null;
      return this.callType(t.text);
    }
    return visibleVariables(this.index, this.at).find((v) => v.name === t.text)?.type ?? null;
  }

  /** Return type of a user function, else of a libc function. */
  private callType(name: string): TypeRef | null {
    const user = this.index.functions.find((f) => f.name === name);
    if (user) return user.returnType;
    const libc = libcSymbol(name);
    return libc ? (libcSignature(libc)?.returnType ?? null) : null;
  }

  /** `(` followed by a type name: a cast, which this evaluator does not type. */
  private isCast(): boolean {
    const next = this.peek(1);
    if (next?.kind !== "identifier") return false;
    const { text } = next;
    if (TYPE_SPECIFIERS.has(text) || TYPE_QUALIFIERS.has(text) || TAG_KEYWORDS.has(text)) return true;
    return this.index.typedefs.some((t) => t.name === text);
  }

  private skipGroup(open: string, close: string): boolean {
    let depth = 0;
    for (; this.i < this.tokens.length; this.i += 1) {
      const text = this.peek()?.text;
      if (text === open) depth += 1;
      else if (text === close && --depth === 0) {
        this.i += 1;
        return true;
      }
    }
    return false;
  }
}

/** Type of a receiver token slice (identifier, `.`/`->` chains, `[…]`, `(*x)`, `(&x)`, calls of known functions). */
export function expressionType(receiver: Tokens, index: SymbolIndex, at: Pos): TypeRef | null {
  if (receiver.length === 0) return null;
  return new ReceiverParser(receiver, index, at).parse();
}

/**
 * null: no `.`/`->` access ends at `at` (after an optional identifier prefix).
 * members []: an access whose receiver does not resolve, or whose operator does not fit its type.
 */
export function memberContextAt(index: SymbolIndex, at: Pos): MemberContext | null {
  const { tokens } = index;
  let end = tokensBefore(tokens, at);
  let prefixColumn = at.column;
  const last = tokens[end - 1];
  if (last?.kind === "identifier" && last.line === at.line && last.column + last.text.length >= at.column) {
    prefixColumn = last.column;
    end -= 1;
  }
  const opToken = tokens[end - 1];
  if (opToken?.text !== "." && opToken?.text !== "->") return null;
  const op = opToken.text;
  const start = receiverStart(tokens, end - 1);
  const type = start === null ? null : expressionType(tokens.slice(start, end - 1), index, at);
  const members = type ? membersOf(type, op, index) : null;
  return { op, members: members ?? [], prefixColumn };
}
