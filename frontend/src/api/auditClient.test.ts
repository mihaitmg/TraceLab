import { describe, expect, it, vi } from "vitest";
import { auditResponse } from "../test/auditFixtures";
import { requestAudit } from "./auditClient";
import { BackendRequestError, type FetchLike } from "./backendRequest";

function reply(status: number, body: unknown, statusText = ""): Response {
  return new Response(typeof body === "string" ? body : JSON.stringify(body), { status, statusText, headers: { "Content-Type": "application/json" } });
}

async function failure(promise: Promise<unknown>): Promise<BackendRequestError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof BackendRequestError) return error;
    throw error;
  }
  throw new Error("expected the audit request to fail");
}

describe("requestAudit", () => {
  it("posts the source and stdin as JSON to the same-origin endpoint", async () => {
    const send = vi.fn<FetchLike>().mockResolvedValue(reply(200, auditResponse("clean")));
    const result = await requestAudit({ code: "int main(void){}", stdin: "4" }, { fetch: send });
    expect(result.is_clean).toBe(true);
    const [url, init] = send.mock.calls[0]!;
    expect(url).toBe("/api/audit");
    expect(init.method).toBe("POST");
    expect(typeof init.body).toBe("string");
    expect(JSON.parse(init.body as string)).toEqual({ code: "int main(void){}", stdin: "4" });
  });

  it("reports a busy server (503) with the server's reason", async () => {
    const send: FetchLike = () => Promise.resolve(reply(503, { detail: "All 4 session slots are in use" }));
    const error = await failure(requestAudit({ code: "x" }, { fetch: send }));
    expect(error.kind).toBe("busy");
    expect(error.message).toContain("All 4 session slots are in use");
  });

  it("reports validation errors", async () => {
    const send: FetchLike = () => Promise.resolve(reply(422, { detail: [{ msg: "Field required" }, { msg: "String too long" }] }));
    const error = await failure(requestAudit({ code: "x" }, { fetch: send }));
    expect(error.kind).toBe("rejected");
    expect(error.message).toContain("Field required; String too long");
  });

  it("falls back to the status line for non-JSON errors", async () => {
    const send: FetchLike = () => Promise.resolve(reply(502, "<html>bad gateway</html>", "Bad Gateway"));
    expect((await failure(requestAudit({ code: "x" }, { fetch: send }))).message).toContain("502 Bad Gateway");
  });

  it("reports an unreachable server, and a cancel as a cancel", async () => {
    const offline: FetchLike = () => Promise.reject(new TypeError("Failed to fetch"));
    expect((await failure(requestAudit({ code: "x" }, { fetch: offline }))).kind).toBe("unreachable");
    const controller = new AbortController();
    controller.abort();
    const aborted: FetchLike = () => Promise.reject(new DOMException("aborted", "AbortError"));
    expect((await failure(requestAudit({ code: "x" }, { fetch: aborted, signal: controller.signal }))).kind).toBe("cancelled");
  });

  it("rejects replies that are not audit reports", async () => {
    const notJson: FetchLike = () => Promise.resolve(reply(200, "{oops"));
    expect((await failure(requestAudit({ code: "x" }, { fetch: notJson }))).kind).toBe("protocol");
    const wrongShape: FetchLike = () => Promise.resolve(reply(200, { status: "finished", errors: [] }));
    expect((await failure(requestAudit({ code: "x" }, { fetch: wrongShape }))).kind).toBe("protocol");
  });

  it("rejects an audit report whose summary is an array", async () => {
    const send: FetchLike = () => Promise.resolve(reply(200, { ...auditResponse("clean"), heap_summary: [] }));
    expect((await failure(requestAudit({ code: "x" }, { fetch: send }))).kind).toBe("protocol");
  });

  it("rejects an audit report without heap sites", async () => {
    const noSites: Partial<ReturnType<typeof auditResponse>> = auditResponse("clean");
    delete noSites.heap_sites;
    const send: FetchLike = () => Promise.resolve(reply(200, noSites));
    expect((await failure(requestAudit({ code: "x" }, { fetch: send }))).kind).toBe("protocol");
  });
});
