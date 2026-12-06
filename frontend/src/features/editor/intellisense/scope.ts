/** Lexical visibility, typedef resolution and aggregate lookup over a `SymbolIndex`. */

import type { AggregateDecl, FunctionDecl, Pos, SymbolIndex, TypeRef, VariableDecl } from "./types";

const MAX_TYPEDEF_HOPS = 16;

export function comparePos(a: Pos, b: Pos): number {
  return a.line - b.line || a.column - b.column;
}

function isVisible(v: VariableDecl, at: Pos): boolean {
  const nameEnd: Pos = { line: v.at.line, column: v.at.column + v.name.length };
  if (comparePos(nameEnd, at) >= 0) return false;
  if (comparePos(v.scope.start, at) >= 0) return false;
  return v.scope.end === null || comparePos(at, v.scope.end) <= 0;
}

/**
 * Variables declared before `at` (the caret is past the declarator's name) and in scope at
 * `at`: innermost scope first, nearest declaration first, shadowed names removed.
 */
export function visibleVariables(index: SymbolIndex, at: Pos): VariableDecl[] {
  const candidates = index.variables.filter((v) => isVisible(v, at));
  candidates.sort((a, b) => comparePos(b.scope.start, a.scope.start) || comparePos(b.at, a.at));
  const seen = new Set<string>();
  return candidates.filter((v) => {
    if (seen.has(v.name)) return false;
    seen.add(v.name);
    return true;
  });
}

/**
 * Follows typedef names in `type.base` (at most 16 hops, cycle-safe), adding each alias's
 * pointers and appending its array dimensions after the outer ones. `text` keeps the type as
 * written; only `base`, `pointers` and `arrays` are resolved.
 */
export function resolveTypedefs(type: TypeRef, index: SymbolIndex): TypeRef {
  let resolved = type;
  const seen = new Set<string>();
  for (let hop = 0; hop < MAX_TYPEDEF_HOPS; hop += 1) {
    const alias = index.typedefs.find((t) => t.name === resolved.base);
    if (!alias || seen.has(alias.name)) break;
    seen.add(alias.name);
    resolved = {
      text: type.text,
      base: alias.type.base,
      pointers: resolved.pointers + alias.type.pointers,
      arrays: [...resolved.arrays, ...alias.type.arrays],
    };
  }
  return resolved;
}

/** The struct or union whose key is `base`, looked up in the whole file; prefers a body with members. */
export function aggregateFor(base: string, index: SymbolIndex): AggregateDecl | null {
  let found: AggregateDecl | null = null;
  for (const decl of index.aggregates) {
    if (decl.key !== base) continue;
    if (found === null || (found.members.length === 0 && decl.members.length > 0)) found = decl;
  }
  return found;
}

/** The definition of function `name` when the file has one, else its first prototype. */
export function functionNamed(name: string, index: SymbolIndex): FunctionDecl | null {
  return index.functions.find((f) => f.name === name && f.body !== null) ?? index.functions.find((f) => f.name === name) ?? null;
}

/** Whether `at` lies inside the body of a function the index knows (an unclosed body runs to the end of the file). */
export function inFunctionBody(at: Pos, index: SymbolIndex): boolean {
  return index.functions.some(({ body }) => body !== null && comparePos(body.start, at) < 0 && (body.end === null || comparePos(at, body.end) < 0));
}
