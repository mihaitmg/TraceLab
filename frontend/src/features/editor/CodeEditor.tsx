/**
 * Monaco C editor with the current execution line highlighted (whole-line tint, gutter
 * arrow, overview ruler mark) and debugger shortcuts bound while the editor has focus.
 */
import Editor, { type OnMount } from "@monaco-editor/react";
import { useEffect, useRef } from "react";
import type * as Monaco from "monaco-editor/editor/editor.api";
import { EDITOR_THEME, type MonacoApi, type MonacoEditor, setupMonaco } from "./monacoSetup";
import type { ShortcutAction } from "../controls/shortcuts";
import { EDITOR_KEYBINDINGS } from "../controls/shortcuts";

const monacoApi = setupMonaco();

export interface CodeEditorProps {
  code: string;
  onChange: (code: string) => void;
  activeLine: number | null;
  /** The previous stop's line, drawn faintly so jumps between lines are easy to follow. */
  previousLine: number | null;
  readOnly: boolean;
  readOnlyMessage: string;
  onShortcut: (action: ShortcutAction) => void;
}

export function CodeEditor({
  code,
  onChange,
  activeLine,
  previousLine,
  readOnly,
  readOnlyMessage,
  onShortcut,
}: CodeEditorProps) {
  const editorRef = useRef<MonacoEditor | null>(null);
  const monacoRef = useRef<MonacoApi | null>(null);
  const decorationsRef = useRef<Monaco.editor.IEditorDecorationsCollection | null>(null);
  const shortcutRef = useRef(onShortcut);

  useEffect(() => {
    shortcutRef.current = onShortcut;
  }, [onShortcut]);

  const handleMount: OnMount = (editor) => {
    // The editor instance comes from our locally bundled Monaco (see monacoSetup.ts).
    editorRef.current = editor;
    monacoRef.current = monacoApi;
    decorationsRef.current = editor.createDecorationsCollection();
    for (const binding of EDITOR_KEYBINDINGS) {
      let keybinding: number = monacoApi.KeyCode[binding.key];
      if (binding.shift) keybinding |= monacoApi.KeyMod.Shift;
      if (binding.ctrlCmd) keybinding |= monacoApi.KeyMod.CtrlCmd;
      editor.addCommand(keybinding, () => {
        shortcutRef.current(binding.action);
      });
    }
  };

  useEffect(() => {
    const editor = editorRef.current;
    const monaco = monacoRef.current;
    const decorations = decorationsRef.current;
    if (!editor || !monaco || !decorations) return;
    const lineCount = editor.getModel()?.getLineCount() ?? 0;
    const valid = (line: number | null): line is number => line !== null && line >= 1 && line <= lineCount;

    const next: Monaco.editor.IModelDeltaDecoration[] = [];
    if (valid(previousLine) && previousLine !== activeLine) {
      next.push({
        range: new monaco.Range(previousLine, 1, previousLine, 1),
        options: { isWholeLine: true, className: "tl-prev-line" },
      });
    }
    if (valid(activeLine)) {
      next.push({
        range: new monaco.Range(activeLine, 1, activeLine, 1),
        options: {
          isWholeLine: true,
          className: "tl-active-line",
          glyphMarginClassName: "tl-active-glyph",
          glyphMarginHoverMessage: { value: "Next statement to execute" },
          overviewRuler: { color: "#38bdf8", position: monaco.editor.OverviewRulerLane.Full },
          stickiness: monaco.editor.TrackedRangeStickiness.NeverGrowsWhenTypingAtEdges,
        },
      });
      editor.revealLineInCenterIfOutsideViewport(activeLine);
    }
    decorations.set(next);
  }, [activeLine, previousLine, code]);

  return (
    <Editor
      height="100%"
      language="c"
      theme={EDITOR_THEME}
      value={code}
      onChange={(value) => {
        onChange(value ?? "");
      }}
      onMount={handleMount}
      loading={<div className="p-4 font-mono text-xs text-slate-500">Loading editor…</div>}
      options={{
        readOnly,
        readOnlyMessage: { value: readOnlyMessage },
        fontSize: 13.5,
        fontFamily: "var(--font-mono)",
        fontLigatures: true,
        glyphMargin: true,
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
      }}
    />
  );
}
