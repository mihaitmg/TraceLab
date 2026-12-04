/** Audit responses recorded from real `run_memcheck` runs over the backend C fixtures. */
import type { AuditResponse, ValgrindDiagnostic } from "../api/contracts";
import recorded from "./fixtures/auditResponses.json";

export type AuditFixture = "leak_and_uaf" | "categories" | "clean" | "compile_error";

export function auditResponse(name: AuditFixture): AuditResponse {
  return structuredClone((recorded as unknown as Record<AuditFixture, AuditResponse>)[name]);
}

export function diagnostic(overrides: Partial<ValgrindDiagnostic> = {}): ValgrindDiagnostic {
  return {
    id: "0x9",
    kind: "InvalidRead",
    what: "Invalid read of size 4",
    auxwhat: [],
    bytes_leaked: 0,
    blocks_leaked: 0,
    file: "target.c",
    line: 7,
    function: "main",
    occurrences: 1,
    stack: [{ ip: "0x401000", fn: "main", file: "target.c", line: 7, is_user_code: true }],
    ...overrides,
  };
}
