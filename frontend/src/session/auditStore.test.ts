import { describe, expect, it } from "vitest";
import { BackendRequestError } from "../api/backendRequest";
import type { AuditRequest, AuditResponse } from "../api/contracts";
import { auditResponse } from "../test/auditFixtures";
import { createAuditStore, failureOf, isStale } from "./auditStore";

interface Pending {
  request: AuditRequest;
  signal: AbortSignal;
  resolve: (result: AuditResponse) => void;
  reject: (error: unknown) => void;
}

function setup() {
  const pending: Pending[] = [];
  let clock = 0;
  const store = createAuditStore({
    request: (request, signal) =>
      new Promise<AuditResponse>((resolve, reject) => {
        pending.push({ request, signal, resolve, reject });
      }),
    now: () => (clock += 250),
  });
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
  return { store, pending, settle };
}

describe("audit store", () => {
  it("runs an audit and keeps the report with its source", async () => {
    const { store, pending, settle } = setup();
    store.getState().run("int main(void){}", "");
    expect(store.getState().status).toBe("running");
    expect(pending[0]!.request).toEqual({ code: "int main(void){}", stdin: null });
    pending[0]!.resolve(auditResponse("clean"));
    await settle();
    expect(store.getState()).toMatchObject({ status: "done", source: { code: "int main(void){}", stdin: "" }, failure: null, durationMs: 250 });
    expect(store.getState().result?.is_clean).toBe(true);
  });

  it("aborts the previous request when a new audit starts and ignores its reply", async () => {
    const { store, pending, settle } = setup();
    store.getState().run("a", "");
    store.getState().run("b", "1");
    expect(pending[0]!.signal.aborted).toBe(true);
    pending[0]!.resolve(auditResponse("leak_and_uaf"));
    pending[1]!.resolve(auditResponse("clean"));
    await settle();
    expect(store.getState().source).toEqual({ code: "b", stdin: "1" });
    expect(store.getState().result?.is_clean).toBe(true);
  });

  it("keeps the last report while re-running, and on cancel", async () => {
    const { store, pending, settle } = setup();
    store.getState().run("a", "");
    pending[0]!.resolve(auditResponse("categories"));
    await settle();
    store.getState().run("a", "");
    expect(store.getState().status).toBe("running");
    expect(store.getState().result).not.toBeNull();
    store.getState().cancel();
    expect(pending[1]!.signal.aborted).toBe(true);
    expect(store.getState().status).toBe("done");
    pending[1]!.reject(new BackendRequestError("cancelled", "cancelled"));
    await settle();
    expect(store.getState().status).toBe("done");
  });

  it("reports failures", async () => {
    const { store, pending, settle } = setup();
    store.getState().run("a", "");
    pending[0]!.reject(new BackendRequestError("busy", "The server is busy."));
    await settle();
    expect(store.getState()).toMatchObject({ status: "failed", failure: { kind: "busy", title: "Server busy", detail: "The server is busy." } });
    store.getState().clear();
    expect(store.getState()).toMatchObject({ status: "idle", result: null, failure: null });
  });

  it("describes unexpected errors", () => {
    expect(failureOf(new Error("boom"))).toEqual({ kind: "internal", title: "Audit failed", detail: "boom" });
    expect(failureOf("weird")).toMatchObject({ kind: "internal", detail: "weird" });
  });

  it("knows when the editor moved on from the audited source", () => {
    const source = { code: "a", stdin: "1" };
    expect(isStale({ source }, "a", "1")).toBe(false);
    expect(isStale({ source }, "b", "1")).toBe(true);
    expect(isStale({ source }, "a", "")).toBe(true);
    expect(isStale({ source: null }, "a", "")).toBe(false);
  });
});

describe("audit store pending source", () => {
  it("names the source of the request in flight until it settles or is cancelled", async () => {
    const { store, pending, settle } = setup();
    expect(store.getState().pending).toBeNull();
    store.getState().run("a", "in");
    expect(store.getState().pending).toEqual({ code: "a", stdin: "in" });
    pending[0]!.resolve(auditResponse("clean"));
    await settle();
    expect(store.getState().pending).toBeNull();
    store.getState().run("b", "");
    store.getState().cancel();
    expect(store.getState().pending).toBeNull();
    store.getState().run("c", "");
    pending[2]!.reject(new BackendRequestError("busy", "full"));
    await settle();
    expect(store.getState().pending).toBeNull();
  });
});
