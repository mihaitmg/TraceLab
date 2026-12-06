/**
 * Static demo: picking an example shows its source at once and loads its bundled
 * recording through the regular import path. The last pick wins: a newer pick aborts the
 * older download, and a result that arrives after it is dropped.
 */
import { createStore, type StoreApi, useStore } from "zustand";
import { fetchPresetRecording } from "../../api/demoRecordings";
import { RecordingError, type TraceRecording } from "../../api/recording";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { importRecording } from "../recording/recordingIo";

export type DemoLoadStatus = "idle" | "loading" | "ready" | "failed";

export interface DemoState {
  status: DemoLoadStatus;
  presetId: string | null;
}

export interface DemoLoaderDeps {
  fetchRecording: (presetId: string, signal: AbortSignal) => Promise<TraceRecording>;
}

export interface DemoLoader {
  store: StoreApi<DemoState>;
  load: (presetId: string) => Promise<void>;
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

export function createDemoLoader(deps: DemoLoaderDeps): DemoLoader {
  const store = createStore<DemoState>()(() => ({ status: "idle", presetId: null }));
  let current: AbortController | null = null;

  const load = async (presetId: string): Promise<void> => {
    current?.abort();
    const controller = new AbortController();
    current = controller;
    const superseded = () => current !== controller;

    traceStore.getState().reset();
    workspaceStore.getState().loadPreset(presetId);
    store.setState({ status: "loading", presetId });
    try {
      const recording = await deps.fetchRecording(presetId, controller.signal);
      if (superseded()) return;
      // Nothing to protect: in the demo the editor only ever holds an example.
      importRecording(recording, () => true);
      store.setState({ status: "ready" });
    } catch (error) {
      if (isAbort(error)) return;
      if (!(error instanceof RecordingError)) throw error;
      if (superseded()) return;
      traceStore.getState().reportImportFailure(error.message);
      store.setState({ status: "failed" });
    }
  };

  return { store, load };
}

const demoLoader = createDemoLoader({
  fetchRecording: (presetId, signal) => fetchPresetRecording(presetId, { signal }),
});

export const demoStore = demoLoader.store;
export const loadDemoPreset = demoLoader.load;

export function useDemo<T>(selector: (state: DemoState) => T): T {
  return useStore(demoStore, selector);
}
