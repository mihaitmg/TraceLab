import { describe, expect, it, vi } from "vitest";
import { profileOf } from "../test/profileFixtures";
import { BackendRequestError, type FetchLike } from "./backendRequest";
import { requestProfile } from "./profileClient";

function reply(status: number, body: unknown): Response {
  return new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

async function failure(promise: Promise<unknown>): Promise<BackendRequestError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof BackendRequestError) return error;
    throw error;
  }
  throw new Error("expected the profile request to fail");
}

describe("requestProfile", () => {
  it("posts the source, stdin and simulate_cache to the same-origin endpoint", async () => {
    const send = vi.fn<FetchLike>().mockResolvedValue(reply(200, profileOf()));
    const result = await requestProfile({ code: "int main(void){}", stdin: null, simulate_cache: true }, { fetch: send });
    expect(result.status).toBe("completed");
    const [url, init] = send.mock.calls[0]!;
    expect(url).toBe("/api/profile");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ code: "int main(void){}", stdin: null, simulate_cache: true });
  });

  it("maps a busy server, a malformed reply and a cancel to typed errors", async () => {
    const busy: FetchLike = () => Promise.resolve(reply(503, { detail: "all 4 session slots are in use" }));
    const busyError = await failure(requestProfile({ code: "x" }, { fetch: busy }));
    expect(busyError.kind).toBe("busy");
    expect(busyError.message).toContain("all 4 session slots are in use");

    const notJson: FetchLike = () => Promise.resolve(reply(200, "{oops"));
    expect((await failure(requestProfile({ code: "x" }, { fetch: notJson }))).message).toBe("The server sent a profile report that is not valid JSON.");
    const wrongShape: FetchLike = () => Promise.resolve(reply(200, { status: "completed", functions: [] }));
    expect((await failure(requestProfile({ code: "x" }, { fetch: wrongShape }))).kind).toBe("protocol");

    const controller = new AbortController();
    controller.abort();
    const aborted: FetchLike = () => Promise.reject(new DOMException("aborted", "AbortError"));
    const cancelled = await failure(requestProfile({ code: "x" }, { fetch: aborted, signal: controller.signal }));
    expect(cancelled.kind).toBe("cancelled");
    expect(cancelled.message).toBe("The profile was cancelled.");
  });

  it("reports a rejected request with the server's reason", async () => {
    const send: FetchLike = () => Promise.resolve(reply(422, { detail: [{ msg: "Input should be a valid boolean" }] }));
    const error = await failure(requestProfile({ code: "x" }, { fetch: send }));
    expect(error.kind).toBe("rejected");
    expect(error.message).toBe("The server rejected the profile request: Input should be a valid boolean.");
  });
});
