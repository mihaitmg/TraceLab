/** Hover values for the editor's own model, through a Monaco hover provider for C. */
import { useEffect, useRef } from "react";
import type { HoverResolver } from "./hoverValues";
import { type MonacoEditor, setupMonaco } from "./monacoSetup";

const monacoApi = setupMonaco();

/** Text right before a word that makes it a member access (`s.x`, `p->x`). */
const MEMBER_ACCESS = /(\.|->)\s*$/;

export function useValueHover(editor: MonacoEditor | null, resolve: HoverResolver | null): void {
  const resolver = useRef(resolve);

  useEffect(() => {
    resolver.current = resolve;
  }, [resolve]);

  useEffect(() => {
    if (!editor) return;
    const provider = monacoApi.languages.registerHoverProvider("c", {
      provideHover: (model, position) => {
        const current = resolver.current;
        if (!current || model !== editor.getModel()) return null;
        const word = model.getWordAtPosition(position);
        if (!word) return null;
        const before = model.getLineContent(position.lineNumber).slice(0, word.startColumn - 1);
        const markdown = current(position.lineNumber, word.word, MEMBER_ACCESS.test(before));
        if (markdown === null) return null;
        return {
          range: { startLineNumber: position.lineNumber, startColumn: word.startColumn, endLineNumber: position.lineNumber, endColumn: word.endColumn },
          contents: [{ value: markdown }],
        };
      },
    });
    return () => {
      provider.dispose();
    };
  }, [editor]);
}
