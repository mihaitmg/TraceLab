/**
 * One 1D array: magnitude bars (or compact cells), syntactically proven index cursors,
 * value-origin source slots and a pulse on every slot that changed since the last stop.
 */
import { AlertCircle, BarChart3, Database, LayoutGrid, Sparkles } from "lucide-react";
import { useState } from "react";
import type { ArraySnapshot, ExecutionSnapshot, GraphNode } from "../../api/contracts";
import { badgeClasses } from "../../components/badgePalette";
import { cn } from "../../lib/cn";
import { shortAddress } from "../../lib/format";
import { arrayDepth, leafDepth } from "../../session/frames";
import {
  type ArrayLayout,
  barHeight,
  type Cell,
  changedSlots,
  cursorLayout,
  defaultLayout,
  elementTypeLabel,
  findPrevious,
  maxMagnitude,
  type OriginMark,
  originSlots,
  ownerNode,
  toCell,
} from "./arrayModel";

export interface ArrayCardProps {
  array: ArraySnapshot;
  frame: ExecutionSnapshot;
  previous: ExecutionSnapshot | null;
  nodes: readonly GraphNode[];
}

export function ArrayCard({ array, frame, previous, nodes }: ArrayCardProps) {
  const cells = array.elements.map(toCell);
  const [layout, setLayout] = useState<ArrayLayout>(() => defaultLayout(array, cells));
  const { cursors, bySlot } = cursorLayout(array, cells.length);
  const colors = badgeClasses(cursors.map((c) => c.name));
  // Value origins are proven in the leaf function's body, so only the leaf's arrays hold their sources.
  const origins = arrayDepth(array, frame) === leafDepth(frame) ? originSlots(array.name, cells.length, frame) : new Map<number, OriginMark[]>();
  const changed = changedSlots(array, findPrevious(array, previous));
  const owner = ownerNode(array.name, nodes);
  const max = maxMagnitude(cells);
  const stackDepth = Math.max(1, ...cells.map((_, i) => (bySlot.get(i)?.length ?? 0) + (origins.get(i)?.length ?? 0)));

  return (
    <article className="rounded-xl border border-line bg-panel/95 shadow-lg" aria-label={`Array ${array.name}`}>
      <header className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
        <span className="flex items-center gap-1.5 rounded-md border border-sky-500/30 bg-sky-500/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-sky-300">
          {owner && <Database className="size-3" />}
          {elementTypeLabel(array)}[{array.capacity ?? cells.length}]
        </span>
        <h3 className="font-mono text-sm font-bold text-slate-100">{array.name}</h3>
        <span className="font-mono text-[11px] text-slate-500">
          {cells.length} {cells.length === 1 ? "element" : "elements"}
          {array.capacity != null && array.capacity !== cells.length && ` · capacity ${String(array.capacity)}`}
        </span>
        {owner && (
          <span className="rounded border border-line bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-slate-400" title={`Buffer owned by the heap struct at ${owner.id}`}>
            in {owner.c_type.replace(/^struct\s+/, "") || "struct"} @ {shortAddress(owner.id)}
          </span>
        )}
        {[...origins.values()].flat().map((mark) => (
          <span key={mark.variable} className="flex items-center gap-1 rounded-md border border-amber-400/70 bg-amber-500/15 px-2 py-0.5 font-mono text-[11px] text-amber-200" title={`${mark.variable} was loaded from this array`}>
            <Sparkles className="size-3 text-amber-300" />
            {mark.variable} = {String(mark.value ?? "?")}
          </span>
        ))}

        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          {cursors.map((cursor) =>
            cursor.outOfBounds ? (
              <span
                key={cursor.name}
                className="flex items-center gap-1 rounded-md border border-rose-500/70 bg-rose-950/80 px-2 py-0.5 font-mono text-[11px] font-bold text-rose-200"
                title={`${cursor.name} = ${String(cursor.index)} is outside [0, ${String(cells.length - 1)}]`}
              >
                <AlertCircle className="size-3" /> {cursor.name} = {cursor.index} (out of bounds)
              </span>
            ) : (
              <span key={cursor.name} className={cn("rounded border px-2 py-0.5 font-mono text-[11px] font-bold", colors.get(cursor.name))}>
                {cursor.name} = {cursor.index}
              </span>
            ),
          )}
          <LayoutToggle layout={layout} onChange={setLayout} />
        </div>
      </header>

      <div className="overflow-x-auto px-3 pb-3 pt-2">
        <div className={cn("inline-flex min-w-full items-end", layout === "bars" ? "gap-2.5" : "gap-1")}>
          {cells.map((cell, i) => (
            <Slot
              key={i}
              index={i}
              cell={cell}
              layout={layout}
              compound={array.is_compound}
              max={max}
              cursorNames={bySlot.get(i) ?? []}
              colors={colors}
              origin={origins.get(i)}
              changed={changed.has(i)}
              step={frame.step}
              stackDepth={stackDepth}
            />
          ))}
        </div>
      </div>
    </article>
  );
}

interface SlotProps {
  index: number;
  cell: Cell;
  layout: ArrayLayout;
  compound: boolean;
  max: number;
  cursorNames: string[];
  colors: Map<string, string>;
  origin: OriginMark[] | undefined;
  changed: boolean;
  step: number;
  stackDepth: number;
}

function Slot({ index, cell, layout, compound, max, cursorNames, colors, origin, changed, step, stackDepth }: SlotProps) {
  const isSource = origin !== undefined;
  const pointed = cursorNames.length > 0;
  const shared = cursorNames.length > 1;
  const negative = cell.metric !== null && cell.metric < 0;
  const tone = isSource ? "source" : shared ? "shared" : pointed ? "pointed" : "idle";

  return (
    <div className={cn("flex shrink-0 flex-col items-center", layout === "bars" ? (compound ? "w-24" : "w-14") : compound ? "w-28" : "w-12")}>
      <div className="mb-1 flex flex-col items-center justify-end gap-1" style={{ minHeight: `${String(stackDepth * 24)}px` }}>
        {cursorNames.map((name) => (
          <span key={name} className={cn("whitespace-nowrap rounded-full border px-1.5 py-px font-mono text-[10px] font-extrabold shadow", colors.get(name))}>
            {name} ↓
          </span>
        ))}
        {origin?.map((mark) => (
          <span
            key={mark.variable}
            className="whitespace-nowrap rounded-md border border-amber-200 bg-amber-400 px-1.5 py-px font-mono text-[10px] font-extrabold text-slate-950 shadow-[0_0_12px_rgba(251,191,36,0.6)]"
            title={`${mark.variable} was loaded from slot [${String(index)}]`}
          >
            {mark.variable} ← [{index}]
          </span>
        ))}
      </div>

      {layout === "bars" && (
        <div
          className={cn(
            "flex h-24 w-full items-end overflow-hidden rounded-t-md border border-b-0 bg-canvas/80 p-1",
            tone === "source" ? "border-amber-400 ring-2 ring-amber-400/30" : tone === "shared" ? "border-amber-400/80" : tone === "pointed" ? "border-sky-400/70" : "border-line",
          )}
        >
          <div
            style={{ height: `${String(barHeight(cell, max))}%` }}
            className={cn(
              "w-full rounded-t-sm transition-[height] duration-300 ease-out",
              cell.isInfinity && "bg-[repeating-linear-gradient(135deg,rgb(139_92_246/0.55)_0_6px,rgb(139_92_246/0.25)_6px_12px)]",
              !cell.isInfinity && tone === "source" && "bg-linear-to-t from-amber-600 via-amber-400 to-yellow-300",
              !cell.isInfinity && tone === "shared" && "bg-linear-to-t from-amber-600 via-emerald-500 to-sky-400",
              !cell.isInfinity && tone === "pointed" && "bg-linear-to-t from-sky-600 to-sky-400",
              !cell.isInfinity && tone === "idle" && (negative ? "bg-linear-to-t from-rose-800 to-rose-500" : "bg-linear-to-t from-slate-700 to-slate-500"),
            )}
          />
        </div>
      )}

      <div
        key={changed ? `changed-${String(step)}` : "stable"}
        className={cn(
          "w-full border px-1 py-1.5 text-center font-mono transition-colors",
          layout === "bars" ? "rounded-b-md" : "rounded-md",
          changed && "animate-change-pulse",
          tone === "source" && "border-amber-400 bg-amber-950/90 text-amber-100",
          tone === "shared" && "border-amber-400 bg-amber-950/80 text-amber-100",
          tone === "pointed" && "border-sky-400 bg-sky-950/90 text-sky-100",
          tone === "idle" && "border-line bg-canvas text-slate-200",
        )}
        title={cell.text}
      >
        {cell.fields ? (
          <div className="flex flex-col gap-0.5 text-left text-[10.5px]">
            {cell.fields.map(([key, value]) => (
              <div key={key} className="flex justify-between gap-1">
                <span className="text-slate-500">{key}</span>
                <span className="truncate font-semibold text-emerald-300">{String(value)}</span>
              </div>
            ))}
          </div>
        ) : (
          <span className={cn("block truncate text-sm font-bold", cell.isInfinity && "text-violet-300")}>{cell.text}</span>
        )}
      </div>

      <div className={cn("mt-1 font-mono text-[10.5px]", isSource || shared ? "font-bold text-amber-400" : pointed ? "font-bold text-sky-400" : "text-slate-500")}>[{index}]</div>
    </div>
  );
}

function LayoutToggle({ layout, onChange }: { layout: ArrayLayout; onChange: (layout: ArrayLayout) => void }) {
  return (
    <div className="ml-1 flex overflow-hidden rounded-md border border-line" role="group" aria-label="Array layout">
      {(["bars", "cells"] as const).map((option) => (
        <button
          key={option}
          type="button"
          aria-pressed={layout === option}
          title={option === "bars" ? "Magnitude bars" : "Compact cells"}
          onClick={() => { onChange(option); }}
          className={cn("cursor-pointer px-1.5 py-1", layout === option ? "bg-slate-700 text-sky-300" : "bg-canvas text-slate-500 hover:text-slate-300")}
        >
          {option === "bars" ? <BarChart3 className="size-3.5" /> : <LayoutGrid className="size-3.5" />}
        </button>
      ))}
    </div>
  );
}
