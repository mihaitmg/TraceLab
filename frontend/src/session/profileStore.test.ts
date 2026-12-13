import { describe, expect, it } from "vitest";
import { BackendRequestError } from "../api/backendRequest";
import type { ProfileRequest, ProfileResponse } from "../api/contracts";
import { costs, profileOf } from "../test/profileFixtures";
import { isStale } from "./onDemandStore";
import { createProfileStore, profileFailureOf } from "./profileStore";

interface Pending {
  request: ProfileRequest;
  signal: AbortSignal;
  resolve: (result: ProfileResponse) => void;
  reject: (error: unknown) => void;
}

function setup() {
  const pending: Pending[] = [];
  let clock = 0;
  const store = createProfileStore({
    request: (request, signal) =>
      new Promise<ProfileResponse>((resolve, reject) => {
        pending.push({ request, signal, resolve, reject });
      }),
    now: () => (clock += 100),
  });
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
  return { store, pending, settle };
}

describe("profile store", () => {
  it("posts simulate_cache and bind_now and echoes them in the profiled source", async () => {
    const { store, pending, settle } = setup();
    store.getState().run("int main(void){}", "", true, false);
    expect(store.getState().status).toBe("running");
    expect(pending[0]!.request).toEqual({ code: "int main(void){}", stdin: null, simulate_cache: true, bind_now: false });
    pending[0]!.resolve(profileOf({ totals: costs({ ir: 42 }) }));
    await settle();
    expect(store.getState()).toMatchObject({ status: "done", source: { code: "int main(void){}", stdin: "", simulateCache: true, bindNow: false }, failure: null, durationMs: 100 });
    expect(store.getState().result?.totals.ir).toBe(42);
  });

  it("aborts the previous request on a newer run and ignores its late reply", async () => {
    const { store, pending, settle } = setup();
    store.getState().run("a", "", false, true);
    store.getState().run("b", "1", true, true);
    expect(pending[0]!.signal.aborted).toBe(true);
    pending[1]!.resolve(profileOf({ totals: costs({ ir: 2 }) }));
    pending[0]!.resolve(profileOf({ totals: costs({ ir: 1 }) }));
    await settle();
    expect(store.getState().source).toEqual({ code: "b", stdin: "1", simulateCache: true, bindNow: true });
    expect(store.getState().result?.totals.ir).toBe(2);
  });

  it("keeps the last result on cancel, and clear forgets it", async () => {
    const { store, pending, settle } = setup();
    store.getState().run("a", "", false, true);
    pending[0]!.resolve(profileOf());
    await settle();
    store.getState().run("a", "", true, true);
    store.getState().cancel();
    expect(pending[1]!.signal.aborted).toBe(true);
    expect(store.getState().status).toBe("done");
    expect(store.getState().result).not.toBeNull();
    expect(store.getState().source?.simulateCache).toBe(false);
    store.getState().clear();
    expect(store.getState()).toMatchObject({ status: "idle", result: null, source: null });
  });

  it("reports failures with profile titles", async () => {
    const { store, pending, settle } = setup();
    store.getState().run("a", "", false, true);
    pending[0]!.reject(new BackendRequestError("busy", "The server is busy."));
    await settle();
    expect(store.getState().failure).toEqual({ kind: "busy", title: "Server busy", detail: "The server is busy." });
    expect(profileFailureOf(new Error("boom"))).toEqual({ kind: "internal", title: "Profile failed", detail: "boom" });
  });

  it("is stale after the source or stdin changes, not after the run options", () => {
    const source = { code: "a", stdin: "1", simulateCache: true, bindNow: false };
    expect(isStale({ source }, "a", "1")).toBe(false);
    expect(isStale({ source }, "b", "1")).toBe(true);
    expect(isStale({ source }, "a", "")).toBe(true);
    expect(isStale({ source: null }, "a", "")).toBe(false);
  });
});
