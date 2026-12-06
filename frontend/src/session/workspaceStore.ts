/**
 * Editor workspace: the C source, its buffer name, program stdin, the selected preset and
 * the breakpoints, persisted locally.
 */
import { useStore } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import { createStore } from "zustand/vanilla";
import { defaultPreset, findPreset } from "../presets";
import { normalizeBreakpoints, toggleLocation, withLines } from "./breakpoints";
import { DEFAULT_SOURCE_NAME, type SourceLocation } from "./sourceFiles";

export interface WorkspaceContent {
  code: string;
  stdin: string;
  presetId: string | null;
  /** The editor buffer's name; breakpoints and coverage are keyed by it. */
  sourceName: string;
}

export interface WorkspaceState extends WorkspaceContent {
  breakpoints: SourceLocation[];
  setCode: (code: string) => void;
  setStdin: (stdin: string) => void;
  loadPreset: (id: string) => void;
  /** Swap in another program wholesale (an imported recording); its breakpoints go. */
  replaceWorkspace: (content: WorkspaceContent) => void;
  toggleBreakpoint: (loc: SourceLocation) => void;
  setBreakpointLines: (file: string, lines: readonly number[]) => void;
  clearBreakpoints: () => void;
}

const fallback = defaultPreset();

export const workspaceStore = createStore<WorkspaceState>()(
  persist(
    (set) => ({
      code: fallback.code,
      stdin: fallback.stdin ?? "",
      presetId: fallback.id,
      sourceName: DEFAULT_SOURCE_NAME,
      breakpoints: [],
      setCode: (code) => {
        set((s) => {
          const preset = s.presetId ? findPreset(s.presetId) : undefined;
          // Editing a preset turns it into the user's own program.
          return { code, presetId: preset?.code === code ? s.presetId : null };
        });
      },
      setStdin: (stdin) => {
        set({ stdin });
      },
      loadPreset: (id) => {
        const preset = findPreset(id);
        if (preset) set({ code: preset.code, stdin: preset.stdin ?? "", presetId: preset.id, breakpoints: [] });
      },
      replaceWorkspace: ({ code, stdin, presetId, sourceName }) => {
        set({ code, stdin, presetId, sourceName, breakpoints: [] });
      },
      toggleBreakpoint: (loc) => {
        set((s) => ({ breakpoints: toggleLocation(s.breakpoints, loc) }));
      },
      setBreakpointLines: (file, lines) => {
        set((s) => ({ breakpoints: withLines(s.breakpoints, file, lines) }));
      },
      clearBreakpoints: () => {
        set({ breakpoints: [] });
      },
    }),
    {
      name: "tracelab.workspace.v1",
      storage: createJSONStorage(() => window.localStorage),
      // Breakpoints and the buffer name are additive fields: the storage key stays v1.
      partialize: (s) => ({ code: s.code, stdin: s.stdin, presetId: s.presetId, sourceName: s.sourceName, breakpoints: s.breakpoints }),
      merge: (persisted, current) => {
        const saved = persisted as Partial<WorkspaceState> | undefined;
        if (!saved || typeof saved.code !== "string" || saved.code.trim() === "") return current;
        return {
          ...current,
          code: saved.code,
          stdin: typeof saved.stdin === "string" ? saved.stdin : "",
          presetId: typeof saved.presetId === "string" ? saved.presetId : null,
          sourceName: typeof saved.sourceName === "string" && saved.sourceName !== "" ? saved.sourceName : DEFAULT_SOURCE_NAME,
          breakpoints: normalizeBreakpoints(saved.breakpoints),
        };
      },
    },
  ),
);

export function useWorkspace<T>(selector: (state: WorkspaceState) => T): T {
  return useStore(workspaceStore, selector);
}
