/** Records produced by the C symbol indexer. Positions are 1-based, columns in UTF-16 code units. */

import type { CToken } from "../../../lib/cLexer";
import type { IncludeDirective, MacroDefinition } from "../../../lib/cDirectives";

export type Pos = Pick<CToken, "line" | "column">;

/** `end` null: the span is unclosed and runs to the end of the file. */
export interface Span {
  start: Pos;
  end: Pos | null;
}

export interface TypeRef {
  /** Display text without a name: `const char *`, `int [10]`, `int (*)(int)`. */
  text: string;
  /** Specifier words without qualifiers (`unsigned long`, `struct Node`, `DNode`): the lookup key. */
  base: string;
  pointers: number;
  /** Dimension texts, outermost first; `""` for `[]`. */
  arrays: string[];
}

export interface MemberDecl {
  name: string;
  type: TypeRef;
  line: number;
}

export interface AggregateDecl {
  kind: "struct" | "union";
  tag: string | null;
  /** `struct Tag`, or `struct @L:C` (position of the `{`) when anonymous. */
  key: string;
  members: MemberDecl[];
  line: number;
}

export interface EnumConstant {
  name: string;
  /** Raw initializer text, null when implicit. */
  value: string | null;
  line: number;
}

export interface EnumDecl {
  tag: string | null;
  constants: EnumConstant[];
  line: number;
}

export interface TypedefDecl {
  name: string;
  type: TypeRef;
  line: number;
}

export interface ParamDecl {
  name: string | null;
  type: TypeRef;
}

export interface FunctionDecl {
  name: string;
  returnType: TypeRef;
  params: ParamDecl[];
  variadic: boolean;
  line: number;
  /** Body braces; null for a prototype. */
  body: Span | null;
}

export interface VariableDecl {
  name: string;
  type: TypeRef;
  kind: "global" | "parameter" | "local";
  /** Position of the declarator's name. */
  at: Pos;
  scope: Span;
  /** Enclosing function name; null for globals. */
  owner: string | null;
}

export interface SymbolIndex {
  file: string;
  tokens: readonly CToken[];
  includes: IncludeDirective[];
  macros: MacroDefinition[];
  aggregates: AggregateDecl[];
  enums: EnumDecl[];
  typedefs: TypedefDecl[];
  functions: FunctionDecl[];
  variables: VariableDecl[];
}
