/**
 * Requests for the code editor from other panels: reveal and flash a source line
 * (click-to-jump from audit diagnostics). Each request carries a fresh `nonce`, so
 * jumping to the same line twice flashes it twice. The editor publishes its cursor here
 * for run-to-cursor and the breakpoint shortcut.
 */
import { createStore, useStore } from "zustand";
import type { SourceLocation } from "./sourceFiles";

export type RevealTone = "error" | "warning" | "info";

export interface LineReveal {
  line: number;
  tone: RevealTone;
  nonce: number;
}

export interface EditorRequests {
  reveal: LineReveal | null;
  revealLine: (line: number, tone?: RevealTone) => void;
  /** Where the editor's caret is; `null` before the editor reported it. */
  cursor: SourceLocation | null;
  setCursor: (cursor: SourceLocation | null) => void;
}

export const editorStore = createStore<EditorRequests>()((set, get) => ({
  reveal: null,
  revealLine: (line, tone = "info") => {
    if (!Number.isInteger(line) || line < 1) return;
    set({ reveal: { line, tone, nonce: (get().reveal?.nonce ?? 0) + 1 } });
  },
  cursor: null,
  setCursor: (cursor) => {
    set({ cursor });
  },
}));

export function useEditorRequests<T>(selector: (state: EditorRequests) => T): T {
  return useStore(editorStore, selector);
}
