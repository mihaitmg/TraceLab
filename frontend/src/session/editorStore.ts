/**
 * Requests for the code editor from other panels: reveal and flash a source line
 * (click-to-jump from audit diagnostics). Each request carries a fresh `nonce`, so
 * jumping to the same line twice flashes it twice. The editor publishes its cursor here
 * for run-to-cursor and the breakpoint shortcut. The heat strip shows execution heat, or
 * allocation heat (Memcheck audit) or CPU heat (Callgrind profile) while a profile or
 * audit of the code on screen offers it.
 */
import { createStore, useStore } from "zustand";
import type { SourceLocation } from "./sourceFiles";

export type RevealTone = "error" | "warning" | "info";

export type HeatMode = "execution" | "allocations" | "cpu";
/** Heat sources that come from an on-demand backend report and may be unavailable. */
export type OptionalHeat = Exclude<HeatMode, "execution">;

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
  /** Ignored for an optional source while it is unavailable. */
  setHeatMode: (mode: HeatMode) => void;
  heatAvailable: Readonly<Record<OptionalHeat, boolean>>;
  /** Losing the source shown falls back to execution heat. */
  setHeatAvailable: (mode: OptionalHeat, available: boolean) => void;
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
    set({ heatMode: mode !== "execution" && !get().heatAvailable[mode] ? "execution" : mode });
  },
  heatAvailable: { allocations: false, cpu: false },
  setHeatAvailable: (mode, available) => {
    const { heatAvailable, heatMode } = get();
    if (heatAvailable[mode] === available) return;
    set({ heatAvailable: { ...heatAvailable, [mode]: available }, ...(!available && heatMode === mode ? { heatMode: "execution" as const } : {}) });
  },
}));

export function useEditorRequests<T>(selector: (state: EditorRequests) => T): T {
  return useStore(editorStore, selector);
}
