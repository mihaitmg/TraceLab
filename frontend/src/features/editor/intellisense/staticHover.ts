/**
 * Static hover text for a C word: its declaration from the symbol index or the libc catalog.
 * Used only when no runtime value answers the hover (see `pickHover`). Declarations go in a
 * C code fence; prose is Markdown-escaped.
 */

import { cursorContext } from "../../../lib/cCursor";
import type { MacroDefinition } from "../../../lib/cDirectives";
import { markdownText } from "../markdown";
import { C_KEYWORD_SET, TAG_KEYWORDS } from "./cLanguage";
import { formatDeclaration, formatSignature } from "./declarations";
import { libcSignature, libcSymbol, type LibcSymbol } from "./libcCatalog";
import { memberContextAt } from "./memberAccess";
import { visibleVariables } from "./scope";
import { indexFor } from "./symbolIndex";
import { tokensBefore } from "./tokenScan";
import type { AggregateDecl, EnumDecl, SymbolIndex, VariableDecl } from "./types";

export interface HoverRequest {
  file: string;
  code: string;
  line: number;
  word: string;
  /** 1-based column of the word's first character. */
  wordStart: number;
}

const IDENTIFIER = /^[A-Za-z_]\w*$/;

/** A C code fence longer than any backtick run inside `code`. */
function fence(code: string): string {
  const longest = Math.max(0, ...Array.from(code.matchAll(/`+/g), (m) => m[0].length));
  const ticks = "`".repeat(Math.max(3, longest + 1));
  return `${ticks}c\n${code}\n${ticks}`;
}

const section = (code: string, prose: string | null = null): string => (prose === null ? fence(code) : `${fence(code)}\n\n${markdownText(prose)}`);

function aggregateName(decl: AggregateDecl, index: SymbolIndex): string {
  if (decl.tag !== null) return decl.key;
  return index.typedefs.find((t) => t.type.base === decl.key && t.type.pointers === 0)?.name ?? `${decl.kind} {…}`;
}

function aggregateText(decl: AggregateDecl): string {
  const head = decl.tag === null ? decl.kind : decl.key;
  const members = decl.members.map((m) => `    ${formatDeclaration(m.type, m.name)};`);
  return `${head} {\n${members.join("\n")}${members.length > 0 ? "\n" : ""}}`;
}

function enumText(decl: EnumDecl): string {
  const constants = decl.constants.map((c) => (c.value === null ? c.name : `${c.name} = ${c.value}`)).join(", ");
  return `enum${decl.tag === null ? "" : ` ${decl.tag}`} { ${constants} }`;
}

function macroText(macro: MacroDefinition): string {
  const head = macro.params === null ? macro.name : `${macro.name}(${macro.params.join(", ")})`;
  return `#define ${head}${macro.body === "" ? "" : ` ${macro.body}`}`;
}

function variableProse(v: VariableDecl): string {
  if (v.kind === "global") return "global";
  return v.kind === "parameter" ? `parameter of ${v.owner ?? "?"}()` : `local in ${v.owner ?? "?"}()`;
}

function tagHover(keyword: string, word: string, index: SymbolIndex): string | null {
  if (keyword === "enum") {
    const decl = index.enums.find((e) => e.tag === word);
    return decl ? section(enumText(decl)) : null;
  }
  const decl = index.aggregates.find((a) => a.tag === word && a.kind === keyword && a.members.length > 0) ?? index.aggregates.find((a) => a.tag === word && a.kind === keyword);
  return decl ? section(aggregateText(decl)) : null;
}

function libcHover(symbol: LibcSymbol, index: SymbolIndex): string {
  const included = new Set(index.includes.filter((i) => i.system).map((i) => i.header));
  const header = symbol.headers.find((h) => included.has(h));
  const shown = header ?? symbol.headers[0] ?? "";
  const signature = libcSignature(symbol);
  const code = `#include <${shown}>\n${signature ? formatSignature(signature).label : symbol.name}`;
  return section(code, header === undefined ? `${symbol.doc}\n\n<${shown}> is not included in this file.` : symbol.doc);
}

/**
 * Resolution order: members after `.` / `->`, a tag after `struct` / `union` / `enum`, visible
 * variables, user functions, macros, typedefs, tags, enum constants, then libc symbols.
 * Keywords, numbers, comments and literals give null.
 */
export function staticHoverAt(request: HoverRequest): string | null {
  const { code, line, word, wordStart } = request;
  if (!IDENTIFIER.test(word) || C_KEYWORD_SET.has(word)) return null;
  if (cursorContext(code, line, wordStart).lexical !== "code") return null;
  const index = indexFor(request.file, code);

  const member = memberContextAt(index, { line, column: wordStart + word.length });
  if (member) {
    const found = member.members.find((m) => m.name === word);
    if (!found) return null;
    const owner = index.aggregates.find((a) => a.members.includes(found));
    return section(formatDeclaration(found.type, found.name), owner ? `member of ${aggregateName(owner, index)}` : "member");
  }

  const before = index.tokens[tokensBefore(index.tokens, { line, column: wordStart }) - 1]?.text;
  if (before !== undefined && TAG_KEYWORDS.has(before)) return tagHover(before, word, index);

  const variable =
    index.variables.find((v) => v.name === word && v.at.line === line && v.at.column === wordStart) ??
    visibleVariables(index, { line, column: wordStart }).find((v) => v.name === word);
  if (variable) return section(formatDeclaration(variable.type, variable.name), variableProse(variable));

  const fn = index.functions.find((f) => f.name === word && f.body !== null) ?? index.functions.find((f) => f.name === word);
  if (fn) return section(formatSignature(fn).label, `${fn.body === null ? "declared" : "defined"} at line ${String(fn.line)}`);

  const macro = index.macros.find((m) => m.name === word);
  if (macro) return section(macroText(macro));

  const alias = index.typedefs.find((t) => t.name === word);
  if (alias) return section(`typedef ${formatDeclaration(alias.type, alias.name)}`);

  const tagged = index.aggregates.find((a) => a.tag === word);
  if (tagged) return tagHover(tagged.kind, word, index);
  if (index.enums.some((e) => e.tag === word)) return tagHover("enum", word, index);

  for (const e of index.enums) {
    const constant = e.constants.find((c) => c.name === word);
    if (constant) return section(constant.value === null ? constant.name : `${constant.name} = ${constant.value}`, e.tag === null ? "enum" : `enum ${e.tag}`);
  }

  const symbol = libcSymbol(word);
  return symbol ? libcHover(symbol, index) : null;
}

/** A runtime value always wins; the static fallback is computed only without one. */
export function pickHover(runtime: string | null, fallback: () => string | null): string | null {
  return runtime ?? fallback();
}
