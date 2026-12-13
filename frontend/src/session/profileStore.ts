/** Valgrind Callgrind profiles on the shared on-demand request store. */
import { useStore } from "zustand";
import type { ProfileRequest, ProfileResponse } from "../api/contracts";
import { requestProfile } from "../api/profileClient";
import {
  createOnDemandStore,
  failureFrom,
  type FailureTitles,
  type OnDemandActions,
  type OnDemandDeps,
  type OnDemandState,
  type RequestFailure,
  type RunSource,
} from "./onDemandStore";

export interface ProfiledSource extends RunSource {
  /** Whether the profile simulated the cache (a choice, not part of staleness). */
  simulateCache: boolean;
  /** Whether it ran with `LD_BIND_NOW=1` (a choice, not part of staleness). */
  bindNow: boolean;
}

export type ProfileState = OnDemandState<ProfileResponse, ProfiledSource>;
export type ProfileStore = ProfileState & OnDemandActions & { run: (code: string, stdin: string, simulateCache: boolean, bindNow: boolean) => void };
export type ProfileStoreDeps = OnDemandDeps<ProfileRequest, ProfileResponse>;

const browserDeps: ProfileStoreDeps = {
  request: (request, signal) => requestProfile(request, { signal }),
  now: () => performance.now(),
};

const FAILURE_TITLES: FailureTitles = {
  busy: "Server busy",
  unreachable: "Server unreachable",
  rejected: "Profile request rejected",
  protocol: "Unexpected profile report",
  cancelled: "Profile cancelled",
  internal: "Profile failed",
};

export function profileFailureOf(error: unknown): RequestFailure {
  return failureFrom(error, FAILURE_TITLES);
}

export function createProfileStore(deps: ProfileStoreDeps = browserDeps) {
  return createOnDemandStore<ProfileRequest, ProfileResponse, ProfiledSource, Pick<ProfileStore, "run">>(deps, FAILURE_TITLES, (start) => ({
    run: (code, stdin, simulateCache, bindNow) => {
      start({ code, stdin: stdin === "" ? null : stdin, simulate_cache: simulateCache, bind_now: bindNow }, { code, stdin, simulateCache, bindNow });
    },
  }));
}

export const profileStore = createProfileStore();

export function useProfile<T>(selector: (state: ProfileStore) => T): T {
  return useStore(profileStore, selector);
}
