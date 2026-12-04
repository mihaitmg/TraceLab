/**
 * Monaco C editor with the current execution line highlighted (whole-line tint, gutter
 * arrow, overview ruler mark), Valgrind diagnostics marked in the gutter, the live
 * memory-safety warnings of the current step marked on the line that committed them,
 * line reveal requests from other panels (click-to-jump), and debugger shortcuts bound
 * while the editor has focus.
 */
import Editor, { type OnMount } from "@monaco-editor/react";
import { useEffect, useRef, useState } from "react";
import type * as Monaco from "monaco-editor/editor/editor.api";
import { EDITOR_THEME, type MonacoApi, type MonacoEditor, setupMonaco } from "./monacoSetup";
import { useEditorRequests } from "../../session/editorStore";
import { markdownText } from "./markdown";
import type { EditorMarker } from "../audit/auditModel";
import type { SafetyMarker } from "../safety/memorySafety";
import type { ShortcutAction } from "../controls/shortcuts";
import { EDITOR_KEYBINDINGS } from "../controls/shortcuts";

const monacoApi = setupMonaco();

/** How long a revealed line stays highlighted. */
const FLASH_MS = 1800;

export interface CodeEditorProps {
  code: string;
  onChange: (code: string) => void;
  activeLine: number | null;
  /** The previous stop's line, drawn faintly so jumps between lines are easy to follow. */
  previousLine: number | null;
  readOnly: boolean;
  readOnlyMessage: string;
  onShortcut: (action: ShortcutAction) => void;
  /** Lines with Valgrind diagnostics for the code shown (empty when the report is outdated). */
  auditMarkers?: readonly EditorMarker[];
  /** Lines whose last execution, just before the current step, read or wrote unsafe memory. */
  safetyMarkers?: readonly SafetyMarker[];
}

const NO_MARKERS: readonly EditorMarker[] = [];
const NO_SAFETY_MARKERS: readonly SafetyMarker[] = [];

export function CodeEditor({
  code,
  onChange,
  activeLine,
  previousLine,
  readOnly,
  readOnlyMessage,
  onShortcut,
  auditMarkers = NO_MARKERS,
  safetyMarkers = NO_SAFETY_MARKERS,
}: CodeEditorProps) {
  const editorRef = useRef<MonacoEditor | null>(null);
  const monacoRef = useRef<MonacoApi | null>(null);
  const decorationsRef = useRef<Monaco.editor.IEditorDecorationsCollection | null>(null);
  const auditRef = useRef<Monaco.editor.IEditorDecorationsCollection | null>(null);
  const safetyRef = useRef<Monaco.editor.IEditorDecorationsCollection | null>(null);
  const flashRef = useRef<Monaco.editor.IEditorDecorationsCollection | null>(null);
  const [mounted, setMounted] = useState(false);
  const reveal = useEditorRequests((s) => s.reveal);
  const shortcutRef = useRef(onShortcut);

  useEffect(() => {
    shortcutRef.current = onShortcut;
  }, [onShortcut]);

  const handleMount: OnMount = (editor) => {
    // The editor instance comes from our locally bundled Monaco (see monacoSetup.ts).
    editorRef.current = editor;
    monacoRef.current = monacoApi;
    decorationsRef.current = editor.createDecorationsCollection();
    auditRef.current = editor.createDecorationsCollection();
    safetyRef.current = editor.createDecorationsCollection();
    flashRef.current = editor.createDecorationsCollection();
    setMounted(true);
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

  useEffect(() => {
    const editor = editorRef.current;
    const monaco = monacoRef.current;
    const collection = auditRef.current;
    if (!mounted || !editor || !monaco || !collection) return;
    const lineCount = editor.getModel()?.getLineCount() ?? 0;
    collection.set(
      auditMarkers
        .filter((m) => m.line >= 1 && m.line <= lineCount)
        .map((marker) => ({
          range: new monaco.Range(marker.line, 1, marker.line, 1),
          options: {
            isWholeLine: true,
            className: marker.severity === "error" ? "tl-audit-error-line" : "tl-audit-warn-line",
            glyphMarginClassName: marker.severity === "error" ? "tl-audit-error-glyph" : "tl-audit-warn-glyph",
            glyphMarginHoverMessage: marker.messages.map((m) => ({ value: `**Valgrind** · ${markdownText(m)}` })),
            overviewRuler: { color: marker.severity === "error" ? "#f43f5e" : "#f59e0b", position: monaco.editor.OverviewRulerLane.Right },
            stickiness: monaco.editor.TrackedRangeStickiness.NeverGrowsWhenTypingAtEdges,
          },
        })),
    );
  }, [mounted, auditMarkers, code]);

  useEffect(() => {
    const editor = editorRef.current;
    const monaco = monacoRef.current;
    const collection = safetyRef.current;
    if (!mounted || !editor || !monaco || !collection) return;
    const lineCount = editor.getModel()?.getLineCount() ?? 0;
    collection.set(
      safetyMarkers
        .filter((m) => m.line >= 1 && m.line <= lineCount)
        .map((marker) => {
          const tone = marker.tone === "error" ? "uaf" : "oob";
          return {
            range: new monaco.Range(marker.line, 1, marker.line, 1),
            options: {
              isWholeLine: true,
              className: `tl-safety-${tone}-line`,
              glyphMarginClassName: `tl-safety-${tone}-glyph`,
              glyphMarginHoverMessage: marker.messages.map((m) => ({ value: `**Memory safety** · ${markdownText(m)}` })),
              overviewRuler: { color: marker.tone === "error" ? "#fb7185" : "#fbbf24", position: monaco.editor.OverviewRulerLane.Left },
              stickiness: monaco.editor.TrackedRangeStickiness.NeverGrowsWhenTypingAtEdges,
            },
          };
        }),
    );
  }, [mounted, safetyMarkers, code]);

  useEffect(() => {
    const editor = editorRef.current;
    const monaco = monacoRef.current;
    const flash = flashRef.current;
    if (!mounted || !reveal || !editor || !monaco || !flash) return;
    const lineCount = editor.getModel()?.getLineCount() ?? 0;
    if (reveal.line > lineCount) return;
    editor.revealLineInCenter(reveal.line, monaco.editor.ScrollType.Smooth);
    editor.setPosition({ lineNumber: reveal.line, column: 1 });
    flash.set([{ range: new monaco.Range(reveal.line, 1, reveal.line, 1), options: { isWholeLine: true, className: `tl-flash-${reveal.tone}` } }]);
    const timer = window.setTimeout(() => {
      flash.clear();
    }, FLASH_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [mounted, reveal]);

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
