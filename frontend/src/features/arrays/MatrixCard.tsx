/**
 * A 2D matrix (`int dp[R][C]` or a heap `int **`) with the resolved `[row][col]` access
 * highlighted: active row and column headers, a crosshair, the target cell, ∞ sentinels,
 * and a pulse on cells written since the last stop.
 */
import { AlertCircle, Grid3X3 } from "lucide-react";
import type { ArraySnapshot, ExecutionSnapshot } from "../../api/contracts";
import { cn } from "../../lib/cn";
import { arrayDepth, scopeAt } from "../../session/frames";
import { type AxisAccess, cellKey, changedCells, elementTypeLabel, findPrevious, isInfinity, isPointerMatrix, matrixFocus, matrixGeometry } from "./arrayModel";

export interface MatrixCardProps {
  matrix: ArraySnapshot;
  frame: ExecutionSnapshot;
  previous: ExecutionSnapshot | null;
}

export function MatrixCard({ matrix, frame, previous }: MatrixCardProps) {
  const geometry = matrixGeometry(matrix);
  const focus = matrixFocus(matrix, geometry);
  const changed = changedCells(matrix, findPrevious(matrix, previous));
  // The matrix belongs to the frame holding it, which may be a caller of the leaf.
  const ownerLocals = scopeAt(frame, arrayDepth(matrix, frame))?.locals ?? frame.stack_frames.locals;
  const pointerMatrix = isPointerMatrix(matrix, ownerLocals);
  const elementType = elementTypeLabel(matrix);
  const activeRow = focus.row?.inBounds ? focus.row.value : null;
  const activeCol = focus.col?.inBounds ? focus.col.value : null;

  return (
    <article className="rounded-xl border border-line bg-panel/95 shadow-lg" aria-label={`Matrix ${matrix.name}`}>
      <header className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
        <span className="flex items-center gap-1.5 rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 font-mono text-[11px] font-semibold text-indigo-300">
          <Grid3X3 className="size-3" />
          {pointerMatrix ? `${elementType} **` : `${elementType}[${String(geometry.rowCount)}][${String(geometry.colCount)}]`}
        </span>
        <h3 className="font-mono text-sm font-bold text-slate-100">{matrix.name}</h3>
        <span className="rounded-full border border-line bg-canvas px-2 font-mono text-[11px] font-bold text-sky-300">
          {geometry.rowCount} × {geometry.colCount}
        </span>
        {pointerMatrix && (
          <span className="rounded border border-amber-500/40 bg-amber-950/40 px-1.5 py-0.5 font-mono text-[10px] text-amber-200" title="Each row is a separate heap block reached through a row pointer">
            heap rows via pointers
          </span>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          {focus.target && (
            <span className="rounded-md border border-amber-400/80 bg-amber-500/20 px-2 py-0.5 font-mono text-[11px] font-bold text-amber-200" title={focus.description ?? undefined}>
              {matrix.name}[{focus.target.row}][{focus.target.col}]
            </span>
          )}
          <AxisChip axis={focus.row} role="row" />
          <AxisChip axis={focus.col} role="col" />
        </div>
      </header>

      <div className="max-h-[480px] overflow-auto p-3">
        <table className="mx-auto border-separate border-spacing-1 font-mono text-xs">
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-20 rounded-md border border-line bg-panel px-2 py-1 text-[10px] font-semibold text-slate-500">r \ c</th>
              {Array.from({ length: geometry.colCount }, (_, c) => (
                <th
                  key={c}
                  scope="col"
                  className={cn(
                    "sticky top-0 z-10 min-w-11 rounded-md border px-1.5 py-1 text-center transition-colors",
                    activeCol === c ? "border-amber-400 bg-amber-950 font-extrabold text-amber-300" : "border-line bg-panel font-medium text-slate-500",
                  )}
                >
                  {activeCol === c && focus.col && <div className="text-[9px] text-amber-400">{focus.col.expression} ↓</div>}[{c}]
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: geometry.rowCount }, (_, r) => {
              const row = geometry.rows[r];
              return (
                <tr key={r}>
                  <th
                    scope="row"
                    className={cn(
                      "sticky left-0 z-10 min-w-12 whitespace-nowrap rounded-md border px-2 py-1 text-center transition-colors",
                      activeRow === r ? "border-sky-400 bg-sky-950 font-extrabold text-sky-300" : "border-line bg-panel font-medium text-slate-500",
                    )}
                  >
                    {activeRow === r && focus.row && <span className="mr-1 text-[9px] text-sky-400">{focus.row.expression} →</span>}[{r}]
                  </th>
                  {Array.from({ length: geometry.colCount }, (_, c) => {
                    const value = row?.[c];
                    const missing = value === undefined;
                    const text = missing ? "" : String(value);
                    const target = focus.target?.row === r && focus.target.col === c;
                    const crosshair = !target && (activeRow === r || activeCol === c);
                    const wasWritten = changed.has(cellKey(r, c));
                    const sentinel = isInfinity(value);
                    const zero = text === "0";
                    return (
                      <td
                        key={wasWritten ? `${String(c)}@${String(frame.step)}` : c}
                        title={missing ? `${matrix.name}[${String(r)}][${String(c)}] not readable (row not allocated or freed)` : `${matrix.name}[${String(r)}][${String(c)}] = ${text}`}
                        className={cn(
                          "h-9 w-11 rounded-md border px-1 text-center align-middle transition-colors",
                          wasWritten && "animate-change-pulse",
                          target && "border-2 border-amber-400 bg-amber-950 font-extrabold text-amber-100 shadow-[0_0_14px_rgba(251,191,36,0.45)]",
                          !target && wasWritten && "border-emerald-400 bg-emerald-950/80 font-bold text-emerald-200",
                          !target && !wasWritten && crosshair && "border-sky-500/50 bg-sky-950/40 text-sky-100",
                          !target && !wasWritten && !crosshair && missing && "border-dashed border-line bg-transparent",
                          !target && !wasWritten && !crosshair && !missing && sentinel && "border-violet-500/30 bg-violet-950/30 text-violet-300",
                          !target && !wasWritten && !crosshair && !missing && !sentinel && (zero ? "border-line bg-canvas text-slate-600" : "border-line-strong bg-panel-raised font-semibold text-emerald-300"),
                        )}
                      >
                        <span className="block max-w-14 truncate">{missing ? "·" : text}</span>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <footer className="flex flex-wrap items-center gap-4 border-t border-line/70 px-4 py-2 font-mono text-[10.5px] text-slate-500">
        <Legend swatch="border-2 border-amber-400 bg-amber-950" label={`target [${focus.row?.expression ?? "row"}][${focus.col?.expression ?? "col"}]`} />
        <Legend swatch="border border-emerald-400 bg-emerald-950" label="written this step" />
        <Legend swatch="border border-violet-500/40 bg-violet-950/40" label="∞ sentinel (INT_MAX)" />
      </footer>
    </article>
  );
}

function AxisChip({ axis, role }: { axis: AxisAccess | null; role: "row" | "col" }) {
  if (!axis) return null;
  if (!axis.inBounds) {
    return (
      <span className="flex items-center gap-1 rounded-md border border-rose-500/70 bg-rose-950/80 px-2 py-0.5 font-mono text-[11px] font-bold text-rose-200">
        <AlertCircle className="size-3" /> {axis.expression} = {axis.value} ({role} out of bounds)
      </span>
    );
  }
  return (
    <span
      className={cn(
        "rounded border px-2 py-0.5 font-mono text-[11px] font-bold",
        role === "row" ? "border-sky-200 bg-sky-400 text-slate-950" : "border-amber-200 bg-amber-400 text-slate-950",
      )}
    >
      {axis.expression} = {axis.value} ({role})
    </span>
  );
}

function Legend({ swatch, label }: { swatch: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={cn("inline-block size-3 rounded-sm", swatch)} />
      {label}
    </span>
  );
}
