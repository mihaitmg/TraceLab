import { Download, Play } from "lucide-react";
import { IconButton } from "../../components/IconButton";
import { useTrace } from "../../session/traceStore";
import { useWorkspace } from "../../session/workspaceStore";
import { DEMO_LOAD_REPLAY_LABEL, DEMO_RUN_HINT } from "./demoCopy";
import { loadDemoPreset, useDemo } from "./demoLoader";

/**
 * The Run slot of the static demo. With an example picked but no trace (its download
 * failed, or the trace was dismissed) it offers to load the replay again, since picking
 * the selected example in the dropdown changes nothing; otherwise Run is disabled.
 */
export function DemoRunSlot() {
  const presetId = useWorkspace((s) => s.presetId);
  const frameCount = useTrace((s) => s.frames.length);
  const loading = useDemo((s) => s.status === "loading");

  if (presetId !== null && frameCount === 0 && !loading) {
    return (
      <IconButton
        tone="primary"
        showLabel
        label={DEMO_LOAD_REPLAY_LABEL}
        icon={<Download className="size-3.5" />}
        onClick={() => {
          void loadDemoPreset(presetId);
        }}
      />
    );
  }
  return (
    // A disabled button gets no pointer events; the wrapper carries the tooltip.
    <span className="inline-flex" title={DEMO_RUN_HINT}>
      <IconButton tone="primary" showLabel label="Run" icon={<Play className="size-3.5" />} disabled />
    </span>
  );
}
