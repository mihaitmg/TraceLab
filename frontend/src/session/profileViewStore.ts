/**
 * How the CPU & cache tab runs and shows a profile: the run options for the next
 * profile (simulated cache, `LD_BIND_NOW`), and the report's scope, minimum share and
 * active metric. The active metric also drives the editor's CPU heat; it falls back to
 * `Ir` whenever a profile without a simulated cache arrives.
 */
import { createStore, useStore } from "zustand";
import { profileStore } from "./profileStore";

/** The cost a report ranks by: instructions, data accesses, or simulated L1 / LL misses. */
export type Metric = "ir" | "data" | "l1" | "ll";
/** Your own functions only, or library code too. */
export type Scope = "user" | "all";

export const MIN_SHARE_DEFAULT = 0.5;

export interface ProfileViewState {
  simulateCache: boolean;
  bindNow: boolean;
  scope: Scope;
  minShare: number;
  metric: Metric;
  setSimulateCache: (value: boolean) => void;
  setBindNow: (value: boolean) => void;
  setScope: (scope: Scope) => void;
  setMinShare: (percent: number) => void;
  setMetric: (metric: Metric) => void;
}

export const PROFILE_VIEW_DEFAULTS = { simulateCache: false, bindNow: true, scope: "user", minShare: MIN_SHARE_DEFAULT, metric: "ir" } as const;

export const profileViewStore = createStore<ProfileViewState>()((set) => ({
  ...PROFILE_VIEW_DEFAULTS,
  setSimulateCache: (simulateCache) => {
    set({ simulateCache });
  },
  setBindNow: (bindNow) => {
    set({ bindNow });
  },
  setScope: (scope) => {
    set({ scope });
  },
  setMinShare: (minShare) => {
    set({ minShare });
  },
  setMetric: (metric) => {
    set({ metric });
  },
}));

profileStore.subscribe((state, previous) => {
  if (state.result !== previous.result && state.result !== null && state.result.cache === null) {
    profileViewStore.setState({ metric: "ir" });
  }
});

export function useProfileView<T>(selector: (state: ProfileViewState) => T): T {
  return useStore(profileViewStore, selector);
}
