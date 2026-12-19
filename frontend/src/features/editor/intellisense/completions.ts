/**
 * The C completion engine: directive names, standard headers, members after `.` / `->`, and
 * a ranked identifier list (scope-aware user symbols, libc, keywords and snippets). Pure: the
 * Monaco adapter maps its candidates onto completion items.
 */

import { cursorContext } from "../../../lib/cCursor";
import { markdownText } from "../markdown";
import { C_KEYWORDS } from "./cLanguage";
import { C_DIRECTIVES, C_SNIPPETS } from "./cSnippets";
import { formatDeclaration, formatSignature } from "./declarations";
import { LIBC_HEADERS, LIBC_SYMBOLS, libcSignature, type LibcSymbol } from "./libcCatalog";
import { memberContextAt } from "./memberAccess";
import { comparePos, functionNamed, visibleVariables } from "./scope";
import { indexFor } from "./symbolIndex";
import type { MemberDecl, Pos, SymbolIndex } from "./types";

export interface CompletionRequest {
  file: string;
  code: string;
  line: number;
  column: number;
  readOnly: boolean;
  triggerCharacter: string | null;
}

export type CandidateKind =
  | "local"
  | "parameter"
  | "global"
  | "field"
  | "function"
  | "struct"
  | "union"
  | "enum"
  | "enumConstant"
  | "typedef"
  | "macro"
  | "keyword"
  | "snippet"
  | "directive"
  | "header"
  | "libcFunction"
  | "libcType"
  | "libcConstant";

export interface Candidate {
  label: string;
  kind: CandidateKind;
  detail: string;
  /** Markdown: libc prose and the missing-header note are escaped so they render literally. */
  documentation: string | null;
  insertText: string;
  snippet: boolean;
  sortText: string;
  filterText: string | null;
  retrigger: boolean;
}

/** Candidates replace `[replaceFrom, column)` on the caret line. */
export interface CompletionResult {
  candidates: Candidate[];
  replaceFrom: number;
}

type Draft = Pick<Candidate, "label" | "kind" | "detail"> & Partial<Omit<Candidate, "label" | "kind" | "detail" | "sortText">>;

const pad = (n: number): string => String(n).padStart(4, "0");
const byText = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0);

function candidate(draft: Draft, sortText: string): Candidate {
  return {
    documentation: null,
    insertText: draft.label,
    snippet: false,
    filterText: null,
    retrigger: false,
    ...draft,
    sortText,
  };
}

/** Text of a 1-based line, without its line break. */
function lineText(code: string, line: number): string {
  let start = 0;
  for (let l = 1; l < line; l += 1) {
    const newline = code.indexOf("\n", start);
    if (newline < 0) return "";
    start = newline + 1;
  }
  const end = code.indexOf("\n", start);
  return code.slice(start, end < 0 ? code.length : end);
}

function directiveCandidates(): Candidate[] {
  return C_DIRECTIVES.map((name, k) => {
    const include = name === "include";
    return candidate(
      {
        label: `#${name}`,
        kind: "directive",
        detail: "preprocessor directive",
        insertText: include ? "include <$0>" : name,
        snippet: include,
        filterText: name,
        retrigger: include,
      },
      pad(k),
    );
  });
}

function headerCandidates(closed: boolean): Candidate[] {
  return LIBC_HEADERS.map((header, k) =>
    candidate({ label: header, kind: "header", detail: "standard header", insertText: closed ? header : `${header}>` }, pad(k)),
  );
}

function fieldCandidates(members: readonly MemberDecl[]): Candidate[] {
  return members.map((m, k) => candidate({ label: m.name, kind: "field", detail: m.type.text }, pad(k)));
}

/** Tier 1 (locals, parameters) and tier 2 (globals, functions, tags, typedefs, enum constants, macros). */
function userCandidates(index: SymbolIndex, at: Pos, names: Set<string>): Candidate[] {
  const out: Candidate[] = [];
  const tiers = { 1: 0, 2: 0 };
  const add = (tier: 1 | 2, draft: Draft): void => {
    out.push(candidate(draft, `${tier}-${pad(tiers[tier]++)}`));
  };
  const addName = (tier: 1 | 2, draft: Draft): void => {
    if (names.has(draft.label)) return;
    names.add(draft.label);
    add(tier, draft);
  };
  const visible = visibleVariables(index, at);
  for (const v of visible) {
    if (v.kind !== "global") addName(1, { label: v.name, kind: v.kind, detail: v.type.text });
  }
  const globals = visible.filter((v) => v.kind === "global").sort((a, b) => comparePos(a.at, b.at));
  for (const v of globals) addName(2, { label: v.name, kind: "global", detail: v.type.text });
  for (const { name } of index.functions) {
    const fn = functionNamed(name, index);
    if (fn) addName(2, { label: name, kind: "function", detail: formatSignature(fn).label });
  }
  // `typedef struct Tag {…} Tag;` names one type twice: list it once, as the typedef.
  const tags = new Set(
    index.typedefs.filter(({ name, type }) => type.pointers === 0 && type.arrays.length === 0 && type.base.endsWith(` ${name}`)).map((td) => td.type.base),
  );
  const tagged = [
    ...index.aggregates.flatMap((a) => (a.tag === null ? [] : [{ tag: a.tag, kind: a.kind, line: a.line }])),
    ...index.enums.flatMap((e) => (e.tag === null ? [] : [{ tag: e.tag, kind: "enum" as const, line: e.line }])),
  ].sort((a, b) => a.line - b.line);
  for (const t of tagged) {
    const key = `${t.kind} ${t.tag}`;
    if (tags.has(key)) continue;
    tags.add(key);
    add(2, { label: t.tag, kind: t.kind, detail: key });
  }
  for (const td of index.typedefs) addName(2, { label: td.name, kind: "typedef", detail: `typedef ${formatDeclaration(td.type, td.name)}` });
  for (const e of index.enums) {
    for (const c of e.constants) addName(2, { label: c.name, kind: "enumConstant", detail: e.tag === null ? "enum" : `enum ${e.tag}` });
  }
  for (const m of index.macros) {
    const detail = m.params === null ? `#define ${m.name} ${m.body}`.trimEnd() : `#define ${m.name}(${m.params.join(", ")})`;
    addName(2, { label: m.name, kind: "macro", detail });
  }
  return out;
}

function libcDraft(symbol: LibcSymbol, header: string, included: boolean): Draft {
  const signature = libcSignature(symbol);
  const kind = signature ? "libcFunction" : symbol.kind === "type" ? "libcType" : "libcConstant";
  const what = signature ? formatSignature(signature).label : symbol.kind;
  const doc = markdownText(symbol.doc);
  const documentation = included ? doc : `${doc}\n\n${markdownText(`Requires #include <${header}>.`)}`;
  return { label: symbol.name, kind, detail: `<${header}> ${what}`, documentation };
}

/** Tier 3 (header included) and tier 5 (header missing), alphabetical; user names hide libc names. */
function libcCandidates(index: SymbolIndex, names: ReadonlySet<string>): Candidate[] {
  const includedHeaders = new Set(index.includes.filter((i) => i.system).map((i) => i.header));
  const out: Candidate[] = [];
  let included = 0;
  let missing = 0;
  const symbols = [...LIBC_SYMBOLS].sort((a, b) => byText(a.name, b.name));
  for (const symbol of symbols) {
    if (names.has(symbol.name)) continue;
    const header = symbol.headers.find((h) => includedHeaders.has(h));
    if (header !== undefined) out.push(candidate(libcDraft(symbol, header, true), `3-${pad(included++)}`));
    else out.push(candidate(libcDraft(symbol, symbol.headers[0] ?? "", false), `5-${pad(missing++)}`));
  }
  return out;
}

/** Tier 4: keywords and snippets, alphabetical, a snippet before its same-label keyword. */
function keywordCandidates(): Candidate[] {
  const drafts: Draft[] = [
    ...C_SNIPPETS.map((s): Draft => ({ label: s.label, kind: "snippet", detail: s.detail, insertText: s.body, snippet: true })),
    ...C_KEYWORDS.map((k): Draft => ({ label: k, kind: "keyword", detail: "keyword" })),
  ];
  drafts.sort((a, b) => byText(a.label, b.label) || (a.kind === "snippet" ? -1 : 0) - (b.kind === "snippet" ? -1 : 0));
  return drafts.map((d, k) => candidate(d, `4-${pad(k)}`));
}

export function completionsAt(request: CompletionRequest): CompletionResult | null {
  const { code, line, column, triggerCharacter } = request;
  if (request.readOnly) return null;
  const context = cursorContext(code, line, column);
  if (context.lexical !== "code") return null;
  const { directive } = context;
  if (directive?.kind === "include") return { candidates: headerCandidates(directive.closed), replaceFrom: column - directive.prefix.length };
  if (directive?.kind === "name") return { candidates: directiveCandidates(), replaceFrom: column - directive.prefix.length };
  if (triggerCharacter === "#" || triggerCharacter === "<") return null;
  const index = indexFor(request.file, code);
  const at: Pos = { line, column };
  const member = memberContextAt(index, at);
  if (member) return { candidates: fieldCandidates(member.members), replaceFrom: member.prefixColumn };
  if (triggerCharacter === "." || triggerCharacter === ">") return null;
  const prefix = /\w*$/.exec(lineText(code, line).slice(0, column - 1))?.[0] ?? "";
  if (/^\d/.test(prefix)) return null;
  const names = new Set<string>();
  const user = userCandidates(index, at, names);
  return { candidates: [...user, ...libcCandidates(index, names), ...keywordCandidates()], replaceFrom: column - prefix.length };
}
