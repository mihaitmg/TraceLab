/**
 * Bundle Monaco locally (no CDN loader): only the editor core, the C tokenizer and the
 * editing features a C source view needs, plus the base editor worker. C IntelliSense needs
 * three contributions: the suggest widget (`suggestController`; `features/suggest/register`
 * would only bring inline completions), parameter hints for signature help, and the snippet
 * controller that inserts snippet completions.
 */
import { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor/editor/editor.api";
import EditorWorker from "monaco-editor/editor/editor.worker?worker";
import "monaco-editor/languages/definitions/cpp/register";
import "monaco-editor/features/bracketMatching/register";
import "monaco-editor/features/clipboard/register";
import "monaco-editor/features/codicon/register";
import "monaco-editor/features/comment/register";
import "monaco-editor/features/contextmenu/register";
import "monaco-editor/features/cursorUndo/register";
import "monaco-editor/features/find/register";
import "monaco-editor/features/folding/register";
import "monaco-editor/features/hover/register";
import "monaco-editor/features/indentation/register";
import "monaco-editor/features/linesOperations/register";
import "monaco-editor/features/multicursor/register";
import "monaco-editor/features/readOnlyMessage/register";
import "monaco-editor/features/smartSelect/register";
import "monaco-editor/features/wordHighlighter/register";
import "monaco-editor/features/wordOperations/register";
import "monaco-editor/editor/contrib/suggest/browser/suggestController";
import "monaco-editor/features/parameterHints/register";
import "monaco-editor/features/snippet/register";

import { EDITOR_THEME, EDITOR_THEME_COLORS, EDITOR_THEME_RULES } from "./theme";

export { EDITOR_THEME };

let configured = false;

export function setupMonaco(): typeof monaco {
  if (configured) return monaco;
  configured = true;
  self.MonacoEnvironment = { getWorker: () => new EditorWorker() };
  monaco.editor.defineTheme(EDITOR_THEME, { base: "vs-dark", inherit: true, rules: EDITOR_THEME_RULES, colors: EDITOR_THEME_COLORS });
  loader.config({ monaco });
  return monaco;
}

export type MonacoApi = typeof monaco;
export type MonacoEditor = monaco.editor.IStandaloneCodeEditor;
