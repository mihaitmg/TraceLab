/** Profile responses for tests: hand-built shapes (recorded ones live in `fixtures/profileResponses.json`). */
import type { FunctionCost, LineCost, ProfileCosts, ProfileResponse } from "../api/contracts";
import recorded from "./fixtures/profileResponses.json";

export function costs(overrides: Partial<ProfileCosts> = {}): ProfileCosts {
  return { ir: 0, dr: 0, dw: 0, i1mr: 0, d1mr: 0, d1mw: 0, ilmr: 0, dlmr: 0, dlmw: 0, ...overrides };
}

export function functionCost(overrides: Partial<FunctionCost> = {}): FunctionCost {
  return { name: "main", file: "target.c", is_user: true, calls: 1, self_cost: costs(), inclusive_cost: costs(), ...overrides };
}

export function lineCost(overrides: Partial<LineCost> = {}): LineCost {
  return { file: "target.c", line: 1, function: "main", calls: 0, self_cost: costs(), inclusive_cost: costs(), ...overrides };
}

export function profileOf(overrides: Partial<ProfileResponse> = {}): ProfileResponse {
  return {
    status: "completed",
    compile_error: null,
    detail: null,
    exit_code: 0,
    signal: null,
    stdout: "",
    stderr: "",
    log: "",
    complete: true,
    call_graph_reliable: true,
    bind_now: true,
    cache: null,
    totals: costs(),
    user_self: costs(),
    functions: [],
    functions_dropped: 0,
    lines: [],
    ...overrides,
  };
}

export type ProfileFixture = "recursion" | "cache" | "timeout" | "compile_error";

/** A response recorded from a real `run_callgrind` run (`make profile-fixtures`). */
export function profileResponse(name: ProfileFixture): ProfileResponse {
  return structuredClone((recorded as unknown as Record<ProfileFixture, ProfileResponse>)[name]);
}
