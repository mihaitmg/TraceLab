/** Every array and matrix visible at the current stop, diffed against the previous one. */
import { BarChart3 } from "lucide-react";
import { EmptyState } from "../../components/EmptyState";
import { selectCurrentFrame, selectPreviousFrame, useTrace } from "../../session/traceStore";
import { ArrayCard } from "./ArrayCard";
import { isMatrix } from "./arrayModel";
import { MatrixCard } from "./MatrixCard";

export function ArrayVisualizer() {
  const frame = useTrace(selectCurrentFrame);
  const previous = useTrace(selectPreviousFrame);

  if (!frame || frame.arrays.length === 0) {
    return (
      <div className="min-h-0 flex-1">
        <EmptyState icon={<BarChart3 className="size-10" strokeWidth={1.5} />} title="No arrays or matrices in scope">
          Step into code that declares a 1D array (<code className="text-sky-400">int a[N]</code>), a 2D matrix (
          <code className="text-indigo-400">int dp[R][C]</code>, <code className="text-indigo-400">int **m</code>) or a struct-owned buffer.
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4">
      {frame.arrays.map((array) =>
        isMatrix(array) ? (
          <MatrixCard key={`${array.name}:matrix`} matrix={array} frame={frame} previous={previous} />
        ) : (
          <ArrayCard key={`${array.name}:array`} array={array} frame={frame} previous={previous} nodes={frame.graph.nodes} />
        ),
      )}
    </div>
  );
}
