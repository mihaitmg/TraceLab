/**
 * Backend endpoints. The client is always served from the backend origin (Docker) or
 * through the Vite dev proxy, so URLs are same-origin unless explicitly overridden.
 */

function override(name: "VITE_TRACE_WS_URL" | "VITE_AUDIT_URL" | "VITE_PROFILE_URL"): string | undefined {
  const value: unknown = import.meta.env[name];
  return typeof value === "string" && value.trim() !== "" ? value.trim() : undefined;
}

export function traceSocketUrl(location: Pick<Location, "protocol" | "host"> = window.location): string {
  const explicit = override("VITE_TRACE_WS_URL");
  if (explicit) return explicit;
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}/ws/trace`;
}

/** Valgrind Memcheck audit endpoint (`POST`), same-origin unless overridden. */
export function auditUrl(): string {
  return override("VITE_AUDIT_URL") ?? "/api/audit";
}

/** Valgrind Callgrind profile endpoint (`POST`), same-origin unless overridden. */
export function profileUrl(): string {
  return override("VITE_PROFILE_URL") ?? "/api/profile";
}
