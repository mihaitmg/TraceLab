/** Every message the static demo shows in place of an action that needs the backend. */

export const DEMO_BADGE_LABEL = "Static demo";
export const DEMO_BADGE_TITLE =
  "Pre-recorded traces replayed in your browser. Editing and tracing your own C needs the TraceLab backend: see the Quickstart (make docker-run or make dev).";

export const DEMO_RUN_HINT = "Static demo: running C needs the TraceLab backend (make docker-run or make dev). Pick an example to replay its recorded trace.";
export const DEMO_EDIT_HINT = "Static demo: each example replays a pre-recorded trace, so its source is read-only.";
export const DEMO_READ_ONLY_MESSAGE = "Static demo: this source replays a pre-recorded trace. Run TraceLab locally (make docker-run or make dev) to edit and trace your own C.";
export const DEMO_STDIN_HINT = "Static demo: stdin is recorded with each trace and cannot be changed here.";
export const DEMO_STDIN_PLACEHOLDER = "No stdin was recorded for this example.";
export const DEMO_TRACE_MODE_HINT = "Static demo: the examples were recorded stepping into calls.";
export const DEMO_WINDOW_HINT = "Static demo: recording windows choose what the backend records; the examples were recorded whole.";

export const DEMO_AUDIT_TITLE = "Memory audit needs the TraceLab backend";
export const DEMO_AUDIT_BODY =
  "Valgrind Memcheck runs your program natively on Linux, so a static page cannot run it. Start TraceLab with make docker-run or make dev to audit programs. The replay's live memory-safety warnings still work here: try “Leak & use-after-free”.";

export const DEMO_AUDIT_UNAVAILABLE = "Allocation heat comes from a Memcheck audit, which needs the backend; this static demo has none";

export const DEMO_PROFILE_TITLE = "CPU profiling needs the TraceLab backend";
export const DEMO_PROFILE_BODY =
  "Valgrind Callgrind runs your program natively on Linux to count every instruction it executes, so a static page cannot run it. Start TraceLab with make docker-run or make dev to profile programs and compare cache-friendly and cache-unfriendly code.";

export const DEMO_PROFILE_UNAVAILABLE = "CPU heat comes from a Callgrind profile, which needs the backend; this static demo has none";

export const DEMO_LOAD_REPLAY_LABEL = "Load replay";
export const DEMO_LOADING_LABEL = "Loading recording…";
export const DEMO_REPLAY_LABEL = "Replay";

export function quickstartUrl(repositoryUrl: string): string {
  return `${repositoryUrl}#quickstart`;
}
