/** C99 and C11 keyword sets shared by the declaration parser and completions. */

const C99_KEYWORDS = [
  "auto", "break", "case", "char", "const", "continue", "default", "do", "double", "else", "enum", "extern",
  "float", "for", "goto", "if", "inline", "int", "long", "register", "restrict", "return", "short", "signed",
  "sizeof", "static", "struct", "switch", "typedef", "union", "unsigned", "void", "volatile", "while",
  "_Bool", "_Complex", "_Imaginary",
] as const;

const C11_KEYWORDS = ["_Alignas", "_Alignof", "_Atomic", "_Generic", "_Noreturn", "_Static_assert", "_Thread_local"] as const;

export const C_KEYWORDS: readonly string[] = [...C99_KEYWORDS, ...C11_KEYWORDS];
export const C_KEYWORD_SET: ReadonlySet<string> = new Set(C_KEYWORDS);

export const TYPE_SPECIFIERS: ReadonlySet<string> = new Set([
  "void", "char", "short", "int", "long", "float", "double", "signed", "unsigned", "_Bool", "_Complex",
]);
export const TYPE_QUALIFIERS: ReadonlySet<string> = new Set(["const", "volatile", "restrict", "_Atomic"]);
export const STORAGE_CLASSES: ReadonlySet<string> = new Set([
  "static", "extern", "register", "auto", "inline", "typedef", "_Thread_local", "_Noreturn",
]);
export const TAG_KEYWORDS: ReadonlySet<string> = new Set(["struct", "union", "enum"]);
