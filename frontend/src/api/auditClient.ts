/** `POST /api/audit`: run the program once under Valgrind Memcheck. */
import { hasStatus, isObject, postJson, type RequestOptions } from "./backendRequest";
import type { AuditRequest, AuditResponse } from "./contracts";
import { auditUrl } from "./endpoints";

const STATUSES = new Set<string>(["completed", "compile_error", "timeout", "error"]);

function isAuditResponse(payload: unknown): payload is AuditResponse {
  return hasStatus(payload, STATUSES) && Array.isArray(payload.errors) && isObject(payload.heap_summary) && isObject(payload.leak_summary) && Array.isArray(payload.heap_sites);
}

export function requestAudit(request: AuditRequest, options: RequestOptions = {}): Promise<AuditResponse> {
  return postJson(auditUrl(), request, isAuditResponse, { action: "audit", report: "an audit report" }, options);
}
