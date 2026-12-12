/**
 * One JSON `POST` to an on-demand backend endpoint (Memcheck audit, Callgrind profile).
 * Every failure (busy server, unreachable server, bad request, malformed reply, cancel)
 * becomes a typed `BackendRequestError`, so callers only tell a report from a failure.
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
  let response: Response;
  try {
    response = await send(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
      ...(options.signal ? { signal: options.signal } : {}),
    });
  } catch (error) {
    if (options.signal?.aborted) throw new BackendRequestError("cancelled", `The ${nouns.action} was cancelled.`);
    throw new BackendRequestError("unreachable", `Could not reach the TraceLab server (${error instanceof Error ? error.message : String(error)}).`);
  }
  if (response.status === 503) {
    throw new BackendRequestError("busy", `The server is busy running other sessions: ${await errorDetail(response)}. Try again in a moment.`);
  }
  if (!response.ok) {
    throw new BackendRequestError("rejected", `The server rejected the ${nouns.action} request: ${await errorDetail(response)}.`);
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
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

export function isObject(value: unknown): value is object {
  return typeof value === "object" && value !== null;
}
