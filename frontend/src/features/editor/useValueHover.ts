/**
 * Hovers for the editor's own model, through one Monaco hover provider for C: the current
 * stop's runtime value when there is one, else the word's static declaration (symbol index or
 * libc catalog). A single provider keeps the two from ever stacking.
 */
import { useEffect, useRef } from "react";
import type { HoverResolver } from "./hoverValues";
import { pickHover, staticHoverAt } from "./intellisense/staticHover";
import { type MonacoEditor, setupMonaco } from "./monacoSetup";

const monacoApi = setupMonaco();

/** Text right before a word that makes it a member access (`s.x`, `p->x`). */
const MEMBER_ACCESS = /(\.|->)\s*$/;

export function useValueHover(editor: MonacoEditor | null, resolve: HoverResolver | null, file: string): void {
  const resolver = useRef(resolve);
  const fileRef = useRef(file);

  useEffect(() => {
    resolver.current = resolve;
  }, [resolve]);

  useEffect(() => {
    fileRef.current = file;
  }, [file]);

  useEffect(() => {
    if (!editor) return;
    const provider = monacoApi.languages.registerHoverProvider("c", {
      provideHover: (model, position) => {
        if (model !== editor.getModel()) return null;
        const word = model.getWordAtPosition(position);
        if (!word) return null;
        const line = position.lineNumber;
        const before = model.getLineContent(line).slice(0, word.startColumn - 1);
        const runtime = resolver.current?.(line, word.word, MEMBER_ACCESS.test(before)) ?? null;
        const markdown = pickHover(runtime, () =>
          staticHoverAt({ file: fileRef.current, code: model.getValue(), line, word: word.word, wordStart: word.startColumn }),
        );
        if (markdown === null) return null;
        return {
          range: { startLineNumber: line, startColumn: word.startColumn, endLineNumber: line, endColumn: word.endColumn },
          contents: [{ value: markdown }],
        };
      },
    });
    return () => {
      provider.dispose();
    };
  }, [editor]);
}
