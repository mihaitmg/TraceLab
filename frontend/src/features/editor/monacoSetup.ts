/**
 * Bundle Monaco locally (no CDN loader): only the editor core, the C tokenizer and the
 * editing features a C source view needs, plus the base editor worker.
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

export const EDITOR_THEME = "tracelab-dark";

let configured = false;

export function setupMonaco(): typeof monaco {
  if (configured) return monaco;
  configured = true;
  self.MonacoEnvironment = { getWorker: () => new EditorWorker() };
  monaco.editor.defineTheme(EDITOR_THEME, {
    base: "vs-dark",
    inherit: true,
    rules: [
      { token: "comment", foreground: "64748b", fontStyle: "italic" },
      { token: "keyword", foreground: "7dd3fc" },
      { token: "number", foreground: "fbbf24" },
      { token: "string", foreground: "86efac" },
      { token: "type", foreground: "c4b5fd" },
    ],
    colors: {
      "editor.background": "#0b1220",
      "editor.lineHighlightBackground": "#111a2e",
      "editorLineNumber.foreground": "#475569",
      "editorLineNumber.activeForeground": "#cbd5e1",
      "editorGutter.background": "#0b1220",
      "editor.selectionBackground": "#1e3a5f",
      "editorIndentGuide.background1": "#1e293b",
    },
  });
  loader.config({ monaco });
  return monaco;
}

export type MonacoApi = typeof monaco;
export type MonacoEditor = monaco.editor.IStandaloneCodeEditor;
