import { describe, expect, it } from "vitest";
import { BackendRequestError, postJson, type FetchLike } from "./backendRequest";

const NOUNS = { action: "audit", report: "an audit report" };
const anything = (payload: unknown): payload is unknown => payload !== undefined;

async function failure(promise: Promise<unknown>): Promise<BackendRequestError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof BackendRequestError) return error;
    throw error;
  }
  throw new Error("expected the request to fail");
}

/** A reply whose body read is interrupted by `controller.abort()`, as a browser does it. */
function abortedWhileReading(status: number, controller: AbortController): FetchLike {
  return () =>
    Promise.resolve({
      status,
      ok: status >= 200 && status < 300,
      statusText: "",
      json: () => {
        controller.abort();
        return Promise.reject(new DOMException("The operation was aborted.", "AbortError"));
      },
    } as unknown as Response);
}

function reply(status: number, body: string, statusText = ""): FetchLike {
  return () => Promise.resolve(new Response(body, { status, statusText }));
}

describe("postJson", () => {
  it.each([200, 400, 503])("reports a cancel while reading a %i body as a cancel", async (status) => {
    const controller = new AbortController();
    const error = await failure(postJson("/api/audit", {}, anything, NOUNS, { fetch: abortedWhileReading(status, controller), signal: controller.signal }));
    expect(error.kind).toBe("cancelled");
    expect(error.message).toBe("The audit was cancelled.");
  });

  it.each([
    [502, "Bad Gateway"],
    [504, "Gateway Timeout"],
  ])("reports a %i from a proxy as an unreachable server, keeping the status line", async (status, statusText) => {
    const error = await failure(postJson("/api/audit", {}, anything, NOUNS, { fetch: reply(status, "<html>proxy</html>", statusText) }));
    expect(error.kind).toBe("unreachable");
    expect(error.message).toContain(`${String(status)} ${statusText}`);
  });

  it("still reports other server errors as rejected", async () => {
    const error = await failure(postJson("/api/audit", {}, anything, NOUNS, { fetch: reply(500, JSON.stringify({ detail: "boom" })) }));
    expect(error.kind).toBe("rejected");
    expect(error.message).toContain("boom");
  });
});
