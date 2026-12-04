import { Share2 } from "lucide-react";
import { EmptyState } from "../../components/EmptyState";
import { selectCurrentFrame, useTrace } from "../../session/traceStore";

/** Placeholder until the pointer and logical graph visualizer lands. */
export function GraphVisualizer() {
  const frame = useTrace(selectCurrentFrame);
  return (
    <EmptyState icon={<Share2 className="size-10" strokeWidth={1.5} />} title={frame ? `${String(frame.graph.nodes.length)} heap node(s) in scope` : "No heap structs yet"}>
      The pointer and logical graph visualizer renders here.
    </EmptyState>
  );
}
