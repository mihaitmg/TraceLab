/**
 * Every array and matrix visible from the inspected frame, diffed against the previous
 * stop. The frame's own arrays come first; each caller still holding arrays follows in
 * a dimmed "Caller scope" section, so `dp` stays on screen while a helper like `min()`
 * runs. Picking a caller in the call stack makes it the inspected frame.
 */
import { BarChart3, CornerDownRight, Layers } from "lucide-react";
import type { ArraySnapshot, ExecutionSnapshot } from "../../api/contracts";
import { EmptyState } from "../../components/EmptyState";
import { leafDepth } from "../../session/frames";
import { selectCurrentFrame, selectInspectedDepth, selectPreviousFrame, useTrace } from "../../session/traceStore";
import { ArrayCard } from "./ArrayCard";
import { type ArrayGroup, groupArraysByFrame, isMatrix } from "./arrayModel";
import { MatrixCard } from "./MatrixCard";

export function ArrayVisualizer() {
  const frame = useTrace(selectCurrentFrame);
  const previous = useTrace(selectPreviousFrame);
  const depth = useTrace(selectInspectedDepth);
  const selectFrame = useTrace((s) => s.selectFrame);

  if (!frame || frame.arrays.length === 0) {
    return (
      <div className="min-h-0 flex-1">
        <EmptyState icon={<BarChart3 className="size-10" strokeWidth={1.5} />} title="No arrays or matrices in scope">
          Step into code that declares a 1D array (<code className="text-sky-400">int a[N]</code>), a heap buffer (
          <code className="text-sky-400">int *v = malloc(...)</code>), a 2D matrix (<code className="text-indigo-400">int dp[R][C]</code>,{" "}
          <code className="text-indigo-400">int **m</code>) or a struct-owned buffer.
        </EmptyState>
      </div>
    );
  }

  const { inspected, callers, hiddenDeeper } = groupArraysByFrame(frame, depth ?? leafDepth(frame));
  const leafFunc = frame.call_stack.at(-1) ?? "";
  // The owning frame is part of the key: recursive frames reuse parameter names (`arr`).
  const cards = (arrays: readonly ArraySnapshot[]) =>
    arrays.map((array) => <ArrayView key={`${String(array.frame_depth)}:${array.name}:${array.kind}`} array={array} frame={frame} previous={previous} />);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4">
      {!inspected.scope.isLeaf && (
        <div role="status" className="flex flex-wrap items-center gap-2 rounded-lg border border-sky-500/30 bg-sky-950/30 px-3 py-2 text-xs text-sky-200">
          <Layers className="size-3.5 shrink-0 text-sky-400" />
          <span>
            Inspecting caller frame <code className="font-mono font-semibold">{inspected.scope.func}()</code>
            {inspected.scope.line !== null && <span className="text-sky-300/70"> · suspended at line {inspected.scope.line}</span>}
            {hiddenDeeper > 0 && (
              <span className="text-sky-300/70">
                {" "}
                · {hiddenDeeper} {hiddenDeeper === 1 ? "array" : "arrays"} of deeper frames hidden
              </span>
            )}
          </span>
          <button
            type="button"
            onClick={() => {
              selectFrame(null);
            }}
            className="ml-auto flex cursor-pointer items-center gap-1 rounded border border-sky-500/40 px-2 py-0.5 font-mono text-[11px] font-semibold text-sky-200 transition-colors hover:bg-sky-500/15"
          >
            <CornerDownRight className="size-3" />
            Back to {leafFunc}()
          </button>
        </div>
      )}
      {inspected.arrays.length > 0 ? (
        cards(inspected.arrays)
      ) : (
        <p className="rounded-lg border border-dashed border-line px-3 py-2 text-xs text-slate-500">
          <code className="font-mono text-slate-300">{inspected.scope.func}()</code> has no arrays or matrices of its own.
        </p>
      )}
      {callers.map((group) => (
        <CallerScope key={`${String(group.scope.depth)}:${group.scope.func}`} group={group}>
          {cards(group.arrays)}
        </CallerScope>
      ))}
    </div>
  );
}

function ArrayView({ array, frame, previous }: { array: ArraySnapshot; frame: ExecutionSnapshot; previous: ExecutionSnapshot | null }) {
  return isMatrix(array) ? <MatrixCard matrix={array} frame={frame} previous={previous} /> : <ArrayCard array={array} frame={frame} previous={previous} nodes={frame.graph.nodes} />;
}

/** A caller's arrays, dimmed until hovered or focused: context, not the current frame. */
function CallerScope({ group, children }: { group: ArrayGroup; children: React.ReactNode }) {
  const title = `Caller scope (${group.scope.func}())`;
  return (
    <section aria-label={title} className="flex flex-col gap-3 opacity-60 transition-opacity duration-150 focus-within:opacity-100 hover:opacity-100">
      <h3 className="flex items-center gap-2 border-t border-line/70 pt-3 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
        <span>
          Caller scope (<code className="font-mono normal-case tracking-normal text-slate-300">{group.scope.func}()</code>)
        </span>
        {group.scope.line !== null && <span className="font-mono normal-case tracking-normal text-slate-600">suspended at line {group.scope.line}</span>}
      </h3>
      {children}
    </section>
  );
}
