/**
 * Breakpoints in the editor's glyph margin (Left lane): a click toggles the line, a faint
 * dot previews it under the pointer, and edits carry breakpoints with their statements
 * (`remapLines`), as do the recording window's bounds; a deleted line's breakpoint
 * disappears. Breakpoints stay editable while
 * the editor is read-only: toggling one never touches the code.
 */
import { useEffect, useLayoutEffect, useRef } from "react";
import type * as Monaco from "monaco-editor/editor/editor.api";
import { normalizeLines, remapLines, toggleLine } from "../../session/breakpoints";
import { workspaceStore } from "../../session/workspaceStore";
import { breakpointHintLayer, breakpointLayer } from "./decorations";
import { type MonacoEditor, setupMonaco } from "./monacoSetup";

const monacoApi = setupMonaco();

export interface BreakpointGutterArgs {
  lines: readonly number[];
  activeLine: number | null;
  onChange: (lines: number[]) => void;
}

const sameLines = (a: readonly number[], b: readonly number[]): boolean => a.length === b.length && a.every((line, i) => line === b[i]);

function glyphLine(target: Monaco.editor.IMouseTarget | null): number | null {
  if (target?.type !== monacoApi.editor.MouseTargetType.GUTTER_GLYPH_MARGIN) return null;
  return target.position.lineNumber;
}

export function useBreakpointGutter(editor: MonacoEditor | null, { lines, activeLine, onChange }: BreakpointGutterArgs): void {
  const linesRef = useRef(lines);
  const activeRef = useRef(activeLine);
  const onChangeRef = useRef(onChange);
  const collections = useRef<{ breakpoints: Monaco.editor.IEditorDecorationsCollection; hint: Monaco.editor.IEditorDecorationsCollection } | null>(null);

  // Layout effects run before the editor wrapper's own effects push new code into the model,
  // so the content listener below always compares against the breakpoints just rendered.
  useLayoutEffect(() => {
    linesRef.current = lines;
    activeRef.current = activeLine;
    onChangeRef.current = onChange;
  }, [lines, activeLine, onChange]);

  useEffect(() => {
    if (!editor) return;
    const model = (): Monaco.editor.ITextModel | null => editor.getModel();
    const lineCount = (): number => model()?.getLineCount() ?? 0;
    const breakpoints = editor.createDecorationsCollection();
    const hint = editor.createDecorationsCollection();
    collections.current = { breakpoints, hint };
    let hintLine: number | null = null;
    let lineLengths = model()?.getLinesContent().map((text) => text.length) ?? [];

    const showHint = (line: number | null) => {
      if (line === hintLine) return;
      hintLine = line;
      hint.set(breakpointHintLayer(line, linesRef.current, lineCount()));
    };
    const commit = (next: number[]) => {
      if (!sameLines(next, linesRef.current)) {
        linesRef.current = next;
        onChangeRef.current(next);
      }
      breakpoints.set(breakpointLayer(next, activeRef.current, lineCount()));
    };

    const subscriptions = [
      editor.onMouseDown((event) => {
        const line = glyphLine(event.target);
        if (line === null || !event.event.leftButton) return;
        commit(toggleLine(linesRef.current, line));
        hintLine = null;
        hint.clear();
      }),
      editor.onMouseMove((event) => {
        showHint(glyphLine(event.target));
      }),
      editor.onMouseLeave(() => {
        showHint(null);
      }),
      editor.onDidChangeModelContent((event) => {
        const before = lineLengths;
        lineLengths = model()?.getLinesContent().map((text) => text.length) ?? [];
        if (event.isFlush) {
          // New code arrived wholesale; the store's breakpoints for it are authoritative.
          breakpoints.set(breakpointLayer(linesRef.current, activeRef.current, lineCount()));
          return;
        }
        const maxColumn = (line: number): number => (before[line - 1] ?? 0) + 1;
        commit(normalizeLines(remapLines(linesRef.current, event.changes, maxColumn), lineCount()));
        workspaceStore.getState().remapWindow(event.changes, maxColumn);
      }),
    ];
    return () => {
      for (const subscription of subscriptions) subscription.dispose();
      breakpoints.clear();
      hint.clear();
      collections.current = null;
    };
  }, [editor]);

  useEffect(() => {
    const layer = collections.current;
    if (!editor || !layer) return;
    layer.breakpoints.set(breakpointLayer(lines, activeLine, editor.getModel()?.getLineCount() ?? 0));
  }, [editor, lines, activeLine]);
}
