/**
 * One JSON `POST` to an on-demand backend endpoint (Memcheck audit, Callgrind profile).
 * Every failure (busy server, unreachable server or proxy gateway error, bad request,
 * malformed reply, cancel at any point) becomes a typed `BackendRequestError`, so callers
 * only tell a report from a failure.
 */

export type BackendErrorKind = "busy" | "unreachable" | "rejected" | "protocol" | "cancelled";

export class BackendRequestError extends Error {
  override readonly name = "BackendRequestError";
  readonly kind: BackendErrorKind;

  constructor(kind: BackendErrorKind, message: string) {
    super(message);
    this.kind = kind;
  }
}

export type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

export interface RequestOptions {
  signal?: AbortSignal;
  fetch?: FetchLike;
}

/** Bad Gateway and Gateway Timeout: a proxy could not get an answer from the server. */
const GATEWAY_FAILURES: ReadonlySet<number> = new Set([502, 504]);

/** How messages name the request: `{ action: "audit", report: "an audit report" }`. */
export interface RequestNouns {
  action: string;
  report: string;
}

/** FastAPI error bodies carry `detail` as a string, or a list of validation errors. */
async function errorDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) {
      return body.detail
        .map((item: unknown) => (typeof item === "object" && item !== null && "msg" in item ? String(item.msg) : String(item)))
        .join("; ");
    }
  } catch {
    // Not JSON: fall back to the status line.
  }
  return `${String(response.status)} ${response.statusText}`.trim();
}

export async function postJson<Res>(
  url: string,
  body: unknown,
  isResponse: (payload: unknown) => payload is Res,
  nouns: RequestNouns,
  options: RequestOptions = {},
): Promise<Res> {
  const send: FetchLike = options.fetch ?? ((input, init) => fetch(input, init));
  // A cancel can land while the body is read too: it is a cancel there, never a bad reply.
  const cancelled = () => new BackendRequestError("cancelled", `The ${nouns.action} was cancelled.`);
  let response: Response;
  try {
    response = await send(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
      ...(options.signal ? { signal: options.signal } : {}),
    });
  } catch (error) {
    if (options.signal?.aborted) throw cancelled();
    throw new BackendRequestError("unreachable", `Could not reach the TraceLab server (${error instanceof Error ? error.message : String(error)}).`);
  }
  if (!response.ok) {
    const detail = await errorDetail(response);
    if (options.signal?.aborted) throw cancelled();
    if (response.status === 503) {
      throw new BackendRequestError("busy", `The server is busy running other sessions: ${detail}. Try again in a moment.`);
    }
    // A gateway answered for the server: the server itself is down or too slow to answer.
    if (GATEWAY_FAILURES.has(response.status)) {
      throw new BackendRequestError("unreachable", `Could not reach the TraceLab server through its proxy (${detail}).`);
    }
    throw new BackendRequestError("rejected", `The server rejected the ${nouns.action} request: ${detail}.`);
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    if (options.signal?.aborted) throw cancelled();
    throw new BackendRequestError("protocol", `The server sent ${nouns.report} that is not valid JSON.`);
  }
  if (!isResponse(payload)) throw new BackendRequestError("protocol", `The server sent ${nouns.report} in an unexpected format.`);
  return payload;
}

/** `payload` is an object whose `status` is one of `statuses`. */
export function hasStatus(payload: unknown, statuses: ReadonlySet<string>): payload is { status: string } & Record<string, unknown> {
  if (typeof payload !== "object" || payload === null) return false;
  const status = (payload as { status?: unknown }).status;
  return typeof status === "string" && statuses.has(status);
}

/** A JSON object: not `null`, not an array. */
export function isObject(value: unknown): value is object {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
