/**
 * One Monaco decorations collection per layer, alive for the editor's lifetime. `setValue`
 * (how a read-only editor receives new code) destroys every decoration of the model, so the
 * layer re-applies its latest decorations after such a flush.
 */
import { useEffect, useRef } from "react";
import type * as Monaco from "monaco-editor/editor/editor.api";
import type { Decorations } from "./decorations";
import type { MonacoEditor } from "./monacoSetup";

export function useDecorationLayer(editor: MonacoEditor | null, decorations: Decorations): void {
  const latest = useRef(decorations);
  const collection = useRef<Monaco.editor.IEditorDecorationsCollection | null>(null);

  useEffect(() => {
    if (!editor) return;
    const layer = editor.createDecorationsCollection(latest.current);
    collection.current = layer;
    const flushes = editor.onDidChangeModelContent((event) => {
      if (event.isFlush) layer.set(latest.current);
    });
    return () => {
      flushes.dispose();
      layer.clear();
      collection.current = null;
    };
  }, [editor]);

  useEffect(() => {
    latest.current = decorations;
    collection.current?.set(decorations);
  }, [decorations]);
}
