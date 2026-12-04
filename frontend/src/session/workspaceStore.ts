/** Editor workspace: the C source, program stdin and selected preset, persisted locally. */
import { useStore } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import { createStore } from "zustand/vanilla";
import { defaultPreset, findPreset } from "../presets";

export interface WorkspaceState {
  code: string;
  stdin: string;
  presetId: string | null;
  setCode: (code: string) => void;
  setStdin: (stdin: string) => void;
  loadPreset: (id: string) => void;
}

const fallback = defaultPreset();

export const workspaceStore = createStore<WorkspaceState>()(
  persist(
    (set) => ({
      code: fallback.code,
      stdin: fallback.stdin ?? "",
      presetId: fallback.id,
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
        if (preset) set({ code: preset.code, stdin: preset.stdin ?? "", presetId: preset.id });
      },
    }),
    {
      name: "tracelab.workspace.v1",
      storage: createJSONStorage(() => window.localStorage),
      partialize: (s) => ({ code: s.code, stdin: s.stdin, presetId: s.presetId }),
      merge: (persisted, current) => {
        const saved = persisted as Partial<WorkspaceState> | undefined;
        if (!saved || typeof saved.code !== "string" || saved.code.trim() === "") return current;
        return {
          ...current,
          code: saved.code,
          stdin: typeof saved.stdin === "string" ? saved.stdin : "",
          presetId: typeof saved.presetId === "string" ? saved.presetId : null,
        };
      },
    },
  ),
);

export function useWorkspace<T>(selector: (state: WorkspaceState) => T): T {
  return useStore(workspaceStore, selector);
}
