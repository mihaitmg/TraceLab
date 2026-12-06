/** Monaco construction options of the C editor, IntelliSense behaviour included. */
import type * as Monaco from "monaco-editor/editor/editor.api";

export function editorOptions(readOnly: boolean, readOnlyMessage: string): Monaco.editor.IStandaloneEditorConstructionOptions {
  return {
    readOnly,
    readOnlyMessage: { value: readOnlyMessage },
    fontSize: 13.5,
    fontFamily: "var(--font-mono)",
    fontLigatures: true,
    glyphMargin: true,
    lineDecorationsWidth: 14,
    lineNumbersMinChars: 3,
    minimap: { enabled: false },
    scrollBeyondLastLine: false,
    smoothScrolling: true,
    cursorBlinking: "smooth",
    renderLineHighlight: readOnly ? "none" : "line",
    padding: { top: 12, bottom: 12 },
    automaticLayout: true,
    tabSize: 4,
    fixedOverflowWidgets: true,
    // C IntelliSense. Strings stay on because the C grammar tokenizes `#include <st` as a
    // string; the completion provider suppresses literals and comments itself.
    quickSuggestions: { other: "on", comments: "off", strings: "on" },
    suggestOnTriggerCharacters: true,
    parameterHints: { enabled: true, cycle: true },
    // Plain word matches from the buffer would duplicate and outrank real C symbols.
    wordBasedSuggestions: "off",
    snippetSuggestions: "inline",
  };
}
