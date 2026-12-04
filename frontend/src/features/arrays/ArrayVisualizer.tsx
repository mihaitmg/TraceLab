import { BarChart3 } from "lucide-react";
import { EmptyState } from "../../components/EmptyState";
import { selectCurrentFrame, useTrace } from "../../session/traceStore";

/** Placeholder until the array and matrix visualizer lands. */
export function ArrayVisualizer() {
  const frame = useTrace(selectCurrentFrame);
  return (
    <EmptyState icon={<BarChart3 className="size-10" strokeWidth={1.5} />} title={frame ? `${String(frame.arrays.length)} array(s) in scope` : "No arrays yet"}>
      The array and matrix visualizer renders here.
    </EmptyState>
  );
}
