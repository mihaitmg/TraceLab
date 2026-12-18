/**
 * Static demo: picking an example shows its source at once and loads its bundled
 * recording through the regular import path. The last import wins: a newer pick or an
 * imported file aborts the older download, and a result that arrives after it is dropped.
 */
import { createStore, type StoreApi, useStore } from "zustand";
import { fetchPresetRecording } from "../../api/demoRecordings";
import { RecordingError, type TraceRecording } from "../../api/recording";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { beginImport, importRecording } from "../recording/recordingIo";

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
  let current: AbortSignal | null = null;

  const load = async (presetId: string): Promise<void> => {
    const signal = beginImport();
    current = signal;
    const superseded = () => signal.aborted;

    traceStore.getState().reset();
    workspaceStore.getState().loadPreset(presetId);
    store.setState({ status: "loading", presetId });
    try {
      const recording = await deps.fetchRecording(presetId, signal);
      if (superseded()) return;
      // Nothing to protect: in the demo the editor only ever holds an example.
      importRecording(recording, () => true);
      store.setState({ status: "ready" });
    } catch (error) {
      if (superseded() && (isAbort(error) || error instanceof RecordingError)) return;
      if (!(error instanceof RecordingError)) throw error;
      traceStore.getState().reportImportFailure(error.message);
      store.setState({ status: "failed" });
    } finally {
      // A newer pick owns the status. Otherwise never leave it loading: an imported file
      // took over (idle), or an unexpected error escaped (failed).
      if (current === signal && store.getState().status === "loading") store.setState({ status: superseded() ? "idle" : "failed" });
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
