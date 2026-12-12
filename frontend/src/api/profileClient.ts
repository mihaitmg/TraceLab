/** `POST /api/profile`: run the program once under Valgrind Callgrind. */
import { hasStatus, isObject, postJson, type RequestOptions } from "./backendRequest";
import type { ProfileRequest, ProfileResponse } from "./contracts";
import { profileUrl } from "./endpoints";

const STATUSES = new Set<string>(["completed", "compile_error", "timeout", "error"]);

function isProfileResponse(payload: unknown): payload is ProfileResponse {
  return (
    hasStatus(payload, STATUSES) &&
    typeof payload.complete === "boolean" &&
    isObject(payload.totals) &&
    isObject(payload.user_self) &&
    Array.isArray(payload.functions) &&
    Array.isArray(payload.lines)
  );
}

export function requestProfile(request: ProfileRequest, options: RequestOptions = {}): Promise<ProfileResponse> {
  return postJson(profileUrl(), request, isProfileResponse, { action: "profile", report: "a profile report" }, options);
}
