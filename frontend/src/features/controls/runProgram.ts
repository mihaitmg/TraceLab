import { IS_DEMO_MODE } from "../../lib/demoMode";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";

/**
 * Trace the editor's program: the Run button and Ctrl+Enter (page and editor) all land
 * here. The static demo has no backend, so it never opens a trace socket.
 */
export function runCurrentProgram(): void {
  if (IS_DEMO_MODE) return;
  const { code, stdin } = workspaceStore.getState();
  traceStore.getState().run(code, stdin);
}
