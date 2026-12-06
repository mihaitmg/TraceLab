/**
 * The editor's colour theme. Token rules cover every token class Monaco's C grammar emits,
 * so no token falls back to the base theme's colour.
 */
import type * as Monaco from "monaco-editor/editor/editor.api";

export const EDITOR_THEME = "tracelab-dark";

/** Keywords that name or qualify a type; every other keyword is a control keyword. */
const C_TYPE_KEYWORDS = [
  "void",
  "char",
  "short",
  "int",
  "long",
  "float",
  "double",
  "signed",
  "unsigned",
  "_Bool",
  "bool",
  "struct",
  "union",
  "enum",
  "typedef",
  "const",
  "volatile",
  "static",
  "extern",
  "register",
  "inline",
  "restrict",
  "auto",
] as const;

const TYPE_COLOR = "c4b5fd";
const BRACKET_COLOR = "cbd5e1";

export const EDITOR_THEME_RULES: Monaco.editor.ITokenThemeRule[] = [
  { token: "comment", foreground: "64748b", fontStyle: "italic" },
  { token: "comment.doc", foreground: "7c8aa5", fontStyle: "italic" },
  { token: "keyword", foreground: "7dd3fc" },
  ...C_TYPE_KEYWORDS.map((word) => ({ token: `keyword.${word}`, foreground: TYPE_COLOR })),
  { token: "keyword.directive", foreground: "f472b6" },
  { token: "string.include.identifier", foreground: "f9a8d4" },
  { token: "identifier", foreground: "e2e8f0" },
  { token: "delimiter", foreground: "94a3b8" },
  ...["curly", "parenthesis", "square", "angle"].map((kind) => ({ token: `delimiter.${kind}`, foreground: BRACKET_COLOR })),
  { token: "number", foreground: "fbbf24" },
  { token: "string", foreground: "86efac" },
  { token: "string.escape", foreground: "fcd34d" },
  { token: "string.invalid", foreground: "fb7185" },
  { token: "annotation", foreground: "a5b4fc" },
];

export const EDITOR_THEME_COLORS: Monaco.editor.IColors = {
  "editor.background": "#0b1220",
  "editor.lineHighlightBackground": "#111a2e",
  "editorLineNumber.foreground": "#475569",
  "editorLineNumber.activeForeground": "#cbd5e1",
  "editorGutter.background": "#0b1220",
  "editor.selectionBackground": "#1e3a5f",
  "editorIndentGuide.background1": "#1e293b",
  // Suggest, parameter-hints and hover widgets (parameter hints use the hover-widget colours).
  "editorWidget.background": "#0f172a",
  "editorWidget.border": "#1e293b",
  "editorWidget.foreground": "#e2e8f0",
  "editorSuggestWidget.background": "#0f172a",
  "editorSuggestWidget.border": "#1e293b",
  "editorSuggestWidget.foreground": "#cbd5e1",
  "editorSuggestWidget.selectedBackground": "#1e3a5f",
  "editorSuggestWidget.selectedForeground": "#f8fafc",
  "editorSuggestWidget.selectedIconForeground": "#f8fafc",
  "editorSuggestWidget.highlightForeground": "#7dd3fc",
  "editorSuggestWidget.focusHighlightForeground": "#7dd3fc",
  "editorSuggestWidgetStatus.foreground": "#64748b",
  "editorHoverWidget.background": "#0f172a",
  "editorHoverWidget.border": "#1e293b",
  "editorHoverWidget.foreground": "#e2e8f0",
  "editorHoverWidget.highlightForeground": "#7dd3fc",
  "editorHoverWidget.statusBarBackground": "#111a2e",
};

/**
 * The foreground the theme gives a token type, resolved the way Monaco resolves it: the
 * longest rule whose token equals the type or is a whole-segment prefix of it wins.
 */
export function themeForegroundFor(tokenType: string): string | null {
  let best: Monaco.editor.ITokenThemeRule | null = null;
  for (const rule of EDITOR_THEME_RULES) {
    if (rule.foreground === undefined) continue;
    const matches = tokenType === rule.token || tokenType.startsWith(`${rule.token}.`);
    if (matches && (best === null || rule.token.length > best.token.length)) best = rule;
  }
  return best?.foreground ?? null;
}
