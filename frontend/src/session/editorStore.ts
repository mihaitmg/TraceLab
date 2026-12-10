/**
 * Requests for the code editor from other panels: reveal and flash a source line
 * (click-to-jump from audit diagnostics). Each request carries a fresh `nonce`, so
 * jumping to the same line twice flashes it twice. The editor publishes its cursor here
 * for run-to-cursor and the breakpoint shortcut. The heat strip shows execution heat, or
 * allocation heat while a matching Memcheck audit offers it.
 */
import { createStore, useStore } from "zustand";
import type { SourceLocation } from "./sourceFiles";

export type RevealTone = "error" | "warning" | "info";

export type HeatMode = "execution" | "allocations";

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
  heatMode: HeatMode;
  /** Ignored for `"allocations"` while no allocation heat is available. */
  setHeatMode: (mode: HeatMode) => void;
  allocationsAvailable: boolean;
  /** Losing allocation heat while it is shown falls back to execution heat. */
  setAllocationsAvailable: (available: boolean) => void;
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
  heatMode: "execution",
  setHeatMode: (mode) => {
    set({ heatMode: mode === "allocations" && !get().allocationsAvailable ? "execution" : mode });
  },
  allocationsAvailable: false,
  setAllocationsAvailable: (available) => {
    set(available ? { allocationsAvailable: true } : { allocationsAvailable: false, heatMode: "execution" });
  },
}));

export function useEditorRequests<T>(selector: (state: EditorRequests) => T): T {
  return useStore(editorStore, selector);
}
