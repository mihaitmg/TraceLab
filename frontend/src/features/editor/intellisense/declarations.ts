/**
 * A tolerant, heuristic C declaration parser over the `lexC` token stream. It reads specifiers,
 * declarators (pointers, arrays, functions, function pointers, pointers to arrays), aggregate
 * and enum bodies, and never throws: an unterminated declaration keeps the declarators parsed
 * so far.
 *
 * Bracket matching is iterative. Recursion is limited to nested aggregate bodies and nested
 * parameter lists, both capped at MAX_DEPTH.
 */

import { lexC, type CToken } from "../../../lib/cLexer";
import { C_KEYWORD_SET, STORAGE_CLASSES, TAG_KEYWORDS, TYPE_QUALIFIERS, TYPE_SPECIFIERS } from "./cLanguage";
import { CLOSE, OPEN, scanGroup, skipBraces, skipInitializer, skipStatement, tokensText, type Tokens } from "./tokenScan";
import type { AggregateDecl, EnumConstant, EnumDecl, FunctionDecl, MemberDecl, ParamDecl, Pos, TypeRef } from "./types";

export interface ParseContext {
  onAggregate(decl: AggregateDecl): void;
  onEnum(decl: EnumDecl): void;
}

export interface ParsedDeclarator {
  name: string;
  /** For a function declarator, the return type. */
  type: TypeRef;
  at: Pos;
  /** `paramsAt[k]` is the position of `params[k]`'s name, or null when it is unnamed. */
  function: { params: ParamDecl[]; variadic: boolean; paramsAt: (Pos | null)[] } | null;
}

export interface ParsedDeclaration {
  isTypedef: boolean;
  declarators: ParsedDeclarator[];
  /** Index after the `;`; of the body `{` when `opensBody`; of an unmatched `}`; or tokens.length. */
  end: number;
  opensBody: boolean;
}


interface Specifiers {
  isTypedef: boolean;
  text: string;
  base: string;
  /** An aggregate body read in the specifiers, not reported yet. */
  aggregate: { decl: AggregateDecl; anonymous: boolean } | null;
  end: number;
}

interface Declarator {
  name: string | null;
  at: Pos | null;
  type: TypeRef;
  function: ParsedDeclarator["function"];
  end: number;
}

const MAX_DEPTH = 64;
/** Tokens that may follow `TypedefName *… name` in a declaration. */
const DECLARATOR_FOLLOW: ReadonlySet<string> = new Set([";", ",", "=", "[", "(", ":"]);
const NO_CONTEXT: ParseContext = { onAggregate: () => undefined, onEnum: () => undefined };

const isName = (t: CToken | undefined): t is CToken => t?.kind === "identifier" && !C_KEYWORD_SET.has(t.text);
const isPointerPart = (t: CToken | undefined): boolean => t !== undefined && (t.text === "*" || TYPE_QUALIFIERS.has(t.text));
const pos = (t: CToken): Pos => ({ line: t.line, column: t.column });

function isDeclarationStart(tokens: Tokens, i: number): boolean {
  const t = tokens[i];
  if (t?.kind !== "identifier") return false;
  const { text } = t;
  if (TYPE_SPECIFIERS.has(text) || TYPE_QUALIFIERS.has(text) || STORAGE_CLASSES.has(text) || TAG_KEYWORDS.has(text)) return true;
  if (text === "_Alignas") return true;
  if (C_KEYWORD_SET.has(text)) return false;
  let k = i + 1;
  while (isPointerPart(tokens[k])) k += 1;
  if (tokens[k]?.text === "(" && tokens[k + 1]?.text === "*") return isGroupedDeclarator(tokens, k);
  return isName(tokens[k]) && DECLARATOR_FOLLOW.has(tokens[k + 1]?.text ?? "");
}

/**
 * `TypedefName (*name[N])` followed by `[` or `(`: a pointer to an array or a function pointer.
 * The trailing bracket keeps a call such as `free(*p);` an expression statement.
 */
function isGroupedDeclarator(tokens: Tokens, open: number): boolean {
  let k = open + 1;
  while (isPointerPart(tokens[k])) k += 1;
  if (!isName(tokens[k])) return false;
  k = readDims(tokens, k + 1, []);
  if (tokens[k]?.text !== ")") return false;
  const follow = tokens[k + 1]?.text;
  return follow === "[" || follow === "(";
}

const dimsText = (arrays: readonly string[]): string => arrays.map((d) => `[${d}]`).join("");

function typeText(spec: string, pointers: number, arrays: readonly string[]): string {
  const stars = pointers > 0 ? ` ${"*".repeat(pointers)}` : "";
  const dims = dimsText(arrays);
  return `${spec}${stars}${dims && !stars ? " " : ""}${dims}`;
}

function readDims(tokens: Tokens, from: number, dims: string[]): number {
  let i = from;
  while (tokens[i]?.text === "[") {
    const { close, end } = scanGroup(tokens, i);
    dims.push(tokensText(tokens, i + 1, close ?? end));
    i = end;
    if (close === null) break;
  }
  return i;
}

function parseEnumBody(tokens: Tokens, open: number, tag: string | null, line: number): { decl: EnumDecl; end: number } {
  const constants: EnumConstant[] = [];
  let i = open + 1;
  while (i < tokens.length) {
    const t = tokens[i];
    if (!t || t.text === ";") break;
    if (t.text === "}") {
      i += 1;
      break;
    }
    if (!isName(t)) {
      i += 1;
      continue;
    }
    let value: string | null = null;
    i += 1;
    if (tokens[i]?.text === "=") {
      const end = skipInitializer(tokens, i + 1);
      value = tokensText(tokens, i + 1, end) || null;
      i = end;
    }
    constants.push({ name: t.text, value, line: t.line });
    if (tokens[i]?.text === ",") i += 1;
  }
  return { decl: { tag, constants, line }, end: i };
}

function parseAggregateBody(
  tokens: Tokens,
  open: number,
  head: { kind: "struct" | "union"; tag: string | null; key: string; line: number },
  ctx: ParseContext,
  depth: number,
): { decl: AggregateDecl; end: number } {
  const members: MemberDecl[] = [];
  const decl: AggregateDecl = { ...head, members };
  if (depth >= MAX_DEPTH) return { decl, end: skipBraces(tokens, open) };
  let i = open + 1;
  while (i < tokens.length) {
    if (tokens[i]?.text === "}") return { decl, end: i + 1 };
    const parsed = parseDeclarationAt(tokens, i, ctx, depth + 1);
    if (!parsed) {
      i = skipStatement(tokens, i);
      continue;
    }
    const { declaration, aggregate } = parsed;
    if (aggregate) {
      if (aggregate.anonymous && declaration.declarators.length === 0) members.push(...aggregate.decl.members);
      else ctx.onAggregate(aggregate.decl);
    }
    for (const d of declaration.declarators) {
      if (!d.function) members.push({ name: d.name, type: d.type, line: d.at.line });
    }
    i = declaration.opensBody ? skipBraces(tokens, declaration.end) : declaration.end;
  }
  return { decl, end: i };
}

function parseSpecifiers(tokens: Tokens, from: number, ctx: ParseContext, depth: number): Specifiers {
  const words: string[] = [];
  const baseWords: string[] = [];
  let isTypedef = false;
  let typeSeen = false;
  let aggregate: Specifiers["aggregate"] = null;
  let i = from;
  for (;;) {
    const t = tokens[i];
    if (t?.kind !== "identifier") break;
    const { text } = t;
    if (STORAGE_CLASSES.has(text)) {
      if (text === "typedef") isTypedef = true;
      i += 1;
    } else if (TYPE_QUALIFIERS.has(text)) {
      words.push(text);
      i += 1;
    } else if (text === "_Alignas") {
      i = tokens[i + 1]?.text === "(" ? scanGroup(tokens, i + 1).end : i + 1;
    } else if (TYPE_SPECIFIERS.has(text)) {
      words.push(text);
      baseWords.push(text);
      typeSeen = true;
      i += 1;
    } else if (TAG_KEYWORDS.has(text) && !typeSeen) {
      i += 1;
      const tagToken = tokens[i];
      const tag = isName(tagToken) ? tagToken.text : null;
      if (tag !== null) i += 1;
      const open = tokens[i];
      const hasBody = open?.text === "{";
      const base = tag !== null ? `${text} ${tag}` : hasBody ? `${text} @${open.line}:${open.column}` : text;
      if (hasBody && text === "enum") {
        const body = parseEnumBody(tokens, i, tag, t.line);
        ctx.onEnum(body.decl);
        i = body.end;
      } else if (hasBody) {
        const kind = text === "union" ? "union" : "struct";
        const body = parseAggregateBody(tokens, i, { kind, tag, key: base, line: t.line }, ctx, depth);
        aggregate = { decl: body.decl, anonymous: tag === null };
        i = body.end;
      }
      words.push(tag === null && hasBody ? `${text} {…}` : base);
      baseWords.push(base);
      typeSeen = true;
    } else if (isName(t) && !typeSeen) {
      words.push(text);
      baseWords.push(text);
      typeSeen = true;
      i += 1;
    } else break;
  }
  return { isTypedef, text: words.join(" ") || "int", base: baseWords.join(" ") || "int", aggregate, end: i };
}

interface ParsedParams {
  params: ParamDecl[];
  paramsAt: (Pos | null)[];
  variadic: boolean;
  /** The list was `(void)`, not `()`: they differ before C23. */
  explicitVoid: boolean;
  end: number;
}

function parseParams(tokens: Tokens, open: number, ctx: ParseContext, depth: number): ParsedParams {
  const { close, end } = scanGroup(tokens, open);
  const params: ParamDecl[] = [];
  const paramsAt: (Pos | null)[] = [];
  let variadic = false;
  let explicitVoid = false;
  if (depth >= MAX_DEPTH) return { params, paramsAt, variadic, explicitVoid, end };
  const stop = close ?? end;
  const slices: [number, number][] = [];
  let level = 0;
  let from = open + 1;
  for (let k = open + 1; k < stop; k += 1) {
    const text = tokens[k]?.text ?? "";
    if (OPEN.has(text)) level += 1;
    else if (CLOSE.has(text)) level -= 1;
    else if (text === "," && level === 0) {
      slices.push([from, k]);
      from = k + 1;
    }
  }
  slices.push([from, stop]);
  for (const [a, b] of slices) {
    const slice = tokens.slice(a, b);
    const texts = slice.map((t) => t.text).join("");
    if (slice.length === 0) continue;
    if (texts === "void" && slices.length === 1) {
      explicitVoid = true;
      continue;
    }
    if (texts === "...") {
      variadic = true;
      continue;
    }
    const spec = parseSpecifiers(slice, 0, ctx, depth + 1);
    const declarator = parseDeclarator(slice, spec.end, spec, ctx, depth + 1);
    params.push({ name: declarator?.name ?? null, type: declarator?.type ?? { text: spec.text, base: spec.base, pointers: 0, arrays: [] } });
    paramsAt.push(declarator?.at ?? null);
  }
  return { params, paramsAt, variadic, explicitVoid, end };
}

function signatureText({ params, variadic, explicitVoid }: ParsedParams): string {
  const parts = params.map((p) => formatDeclaration(p.type, p.name));
  if (variadic) parts.push("...");
  return parts.length === 0 && explicitVoid ? "void" : parts.join(", ");
}

function parseDeclarator(tokens: Tokens, from: number, spec: Specifiers, ctx: ParseContext, depth: number): Declarator | null {
  let i = from;
  let pointers = 0;
  while (isPointerPart(tokens[i])) {
    if (tokens[i]?.text === "*") pointers += 1;
    i += 1;
  }
  if (tokens[i]?.text === "(" && tokens[i + 1]?.text === "*") {
    let k = i + 1;
    let inner = 0;
    while (isPointerPart(tokens[k])) {
      if (tokens[k]?.text === "*") inner += 1;
      k += 1;
    }
    const nameToken = tokens[k];
    const named = isName(nameToken);
    if (named) k += 1;
    const dims: string[] = [];
    k = readDims(tokens, k, dims);
    if (tokens[k]?.text !== ")") return null;
    k += 1;
    const name = named ? nameToken.text : null;
    const at = named ? pos(nameToken) : null;
    const outer = typeText(spec.text, pointers, []);
    const lead = `${outer}${pointers > 0 ? "" : " "}(${"*".repeat(inner)}`;
    if (tokens[k]?.text === "[") {
      // Pointer to array, `T (*p)[N]`: elements of `T` with its outer stars, so `(*p)[i]` types as `T`.
      const elementDims: string[] = [];
      k = readDims(tokens, k, elementDims);
      const text = `${lead}${dimsText(dims)})${dimsText(elementDims)}`;
      return { name, at, type: { text, base: spec.base, pointers: pointers + inner, arrays: [...dims, ...elementDims] }, function: null, end: k };
    }
    if (tokens[k]?.text !== "(") {
      // Only parenthesized, `T (*p)`: a plain pointer, not a function pointer.
      const stars = pointers + inner;
      return { name, at, type: { text: typeText(spec.text, stars, dims), base: spec.base, pointers: stars, arrays: dims }, function: null, end: k };
    }
    const params = parseParams(tokens, k, ctx, depth);
    const sig = signatureText(params);
    k = params.end;
    const type: TypeRef = { text: `${lead}${dimsText(dims)})(${sig})`, base: `${lead})(${sig})`, pointers: inner, arrays: dims };
    return { name, at, type, function: null, end: k };
  }
  const nameToken = tokens[i];
  const named = isName(nameToken);
  if (!named && i === from) return null;
  if (named) i += 1;
  const dims: string[] = [];
  i = readDims(tokens, i, dims);
  let fn: Declarator["function"] = null;
  if (named && dims.length === 0 && tokens[i]?.text === "(") {
    const params = parseParams(tokens, i, ctx, depth);
    fn = { params: params.params, variadic: params.variadic, paramsAt: params.paramsAt };
    i = params.end;
  }
  const type: TypeRef = { text: typeText(spec.text, pointers, dims), base: spec.base, pointers, arrays: dims };
  return { name: named ? nameToken.text : null, at: named ? pos(nameToken) : null, type, function: fn, end: i };
}

function parseDeclarationAt(
  tokens: Tokens,
  start: number,
  ctx: ParseContext,
  depth: number,
): { declaration: ParsedDeclaration; aggregate: Specifiers["aggregate"] } | null {
  if (!isDeclarationStart(tokens, start)) return null;
  const spec = parseSpecifiers(tokens, start, ctx, depth);
  const declarators: ParsedDeclarator[] = [];
  let i = spec.end;
  let opensBody = false;
  for (;;) {
    const d = parseDeclarator(tokens, i, spec, ctx, depth);
    if (d) {
      i = d.end;
      if (d.name !== null && d.at !== null) declarators.push({ name: d.name, type: d.type, at: d.at, function: d.function });
      if (d.function && declarators.length === 1 && tokens[i]?.text === "{") {
        opensBody = true;
        break;
      }
      if (tokens[i]?.text === "=" || tokens[i]?.text === ":") i = skipInitializer(tokens, i + 1);
      if (tokens[i]?.text === ",") {
        i += 1;
        continue;
      }
    }
    if (tokens[i]?.text === ";") i += 1;
    break;
  }
  return { declaration: { isTypedef: spec.isTypedef, declarators, end: i, opensBody }, aggregate: spec.aggregate };
}

export function parseDeclaration(tokens: Tokens, start: number, ctx: ParseContext): ParsedDeclaration | null {
  const parsed = parseDeclarationAt(tokens, start, ctx, 0);
  if (!parsed) return null;
  if (parsed.aggregate) ctx.onAggregate(parsed.aggregate.decl);
  return parsed.declaration;
}

export function parsePrototype(text: string): FunctionDecl | null {
  const d = parseDeclaration(lexC(text), 0, NO_CONTEXT)?.declarators[0];
  if (!d?.function) return null;
  return { name: d.name, returnType: d.type, params: d.function.params, variadic: d.function.variadic, line: d.at.line, body: null };
}

export function formatDeclaration(type: TypeRef, name: string | null): string {
  if (name === null) return type.text;
  const pointerGroup = type.text.indexOf("(*");
  if (pointerGroup >= 0) {
    let k = pointerGroup + 1;
    while (type.text[k] === "*") k += 1;
    return type.text.slice(0, k) + name + type.text.slice(k);
  }
  const dims = dimsText(type.arrays);
  const hasDims = dims !== "" && type.text.endsWith(dims);
  const core = hasDims ? type.text.slice(0, -dims.length).trimEnd() : type.text;
  return `${core}${core.endsWith("*") ? "" : " "}${name}${hasDims ? dims : ""}`;
}

export function formatSignature(fn: Pick<FunctionDecl, "name" | "returnType" | "params" | "variadic">): {
  label: string;
  parameters: [number, number][];
} {
  const ret = fn.returnType.text;
  let label = `${ret}${ret.endsWith("*") ? "" : " "}${fn.name}(`;
  const parts = fn.params.map((p) => formatDeclaration(p.type, p.name));
  if (fn.variadic) parts.push("...");
  const parameters: [number, number][] = [];
  if (parts.length === 0) return { label: `${label}void)`, parameters };
  parts.forEach((part, k) => {
    if (k > 0) label += ", ";
    parameters.push([label.length, label.length + part.length]);
    label += part;
  });
  return { label: `${label})`, parameters };
}
