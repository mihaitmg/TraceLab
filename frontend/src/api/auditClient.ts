/**
 * `POST /api/audit`: run the program once under Valgrind Memcheck. Every failure
 * (busy server, unreachable server, bad request, malformed reply) is turned into a
 * typed `AuditRequestError`, so callers only distinguish a report from a failure.
 */
import type { AuditRequest, AuditResponse } from "./contracts";
import { auditUrl } from "./endpoints";

export type AuditErrorKind = "busy" | "unreachable" | "rejected" | "protocol" | "cancelled";

export class AuditRequestError extends Error {
  override readonly name = "AuditRequestError";
  readonly kind: AuditErrorKind;

  constructor(kind: AuditErrorKind, message: string) {
    super(message);
    this.kind = kind;
  }
}

const STATUSES = new Set<string>(["completed", "compile_error", "timeout", "error"]);

export type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

function isAuditResponse(payload: unknown): payload is AuditResponse {
  if (typeof payload !== "object" || payload === null) return false;
  const value = payload as Partial<Record<keyof AuditResponse, unknown>>;
  return (
    typeof value.status === "string" &&
    STATUSES.has(value.status) &&
    Array.isArray(value.errors) &&
    typeof value.heap_summary === "object" &&
    value.heap_summary !== null &&
    typeof value.leak_summary === "object" &&
    value.leak_summary !== null
  );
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

export async function requestAudit(request: AuditRequest, options: { signal?: AbortSignal; fetch?: FetchLike } = {}): Promise<AuditResponse> {
  const send: FetchLike = options.fetch ?? ((input, init) => fetch(input, init));
  let response: Response;
  try {
    response = await send(auditUrl(), {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(request),
      ...(options.signal ? { signal: options.signal } : {}),
    });
  } catch (error) {
    if (options.signal?.aborted) throw new AuditRequestError("cancelled", "The audit was cancelled.");
    throw new AuditRequestError("unreachable", `Could not reach the TraceLab server (${error instanceof Error ? error.message : String(error)}).`);
  }
  if (response.status === 503) {
    throw new AuditRequestError("busy", `The server is busy running other sessions: ${await errorDetail(response)}. Try again in a moment.`);
  }
  if (!response.ok) {
    throw new AuditRequestError("rejected", `The server rejected the audit request: ${await errorDetail(response)}.`);
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw new AuditRequestError("protocol", "The server sent an audit report that is not valid JSON.");
  }
  if (!isAuditResponse(payload)) throw new AuditRequestError("protocol", "The server sent an audit report in an unexpected format.");
  return payload;
}
