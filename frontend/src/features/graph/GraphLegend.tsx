/** Compact key for node and edge states, matching `nodeSvg.ts` and `cyStyles.ts`. */
import type { Ref } from "react";
import type { ViewMode } from "./graphModel";

const PHYSICAL = [
  { label: "pointed by a local", swatch: "border-2 border-sky-400" },
  { label: "freed", swatch: "border-2 border-dashed border-red-500" },
  { label: "tcache-poisoned", swatch: "border-2 border-dotted border-fuchsia-500" },
  { label: "leaked (unreachable)", swatch: "border-2 border-dotted border-orange-500" },
  { label: "out of scope (grace)", swatch: "border-2 border-dashed border-slate-600 opacity-60" },
] as const;

const EDGES = [
  { label: "active edge", swatch: "h-0.5 bg-amber-500" },
  { label: "dangling reference", swatch: "h-0 border-t-2 border-dashed border-red-500" },
] as const;

export function GraphLegend({ view, ref }: { view: ViewMode; ref?: Ref<HTMLDivElement> }) {
  const items =
    view === "physical"
      ? [...PHYSICAL, EDGES[1]]
      : [{ label: "pointed by a local", swatch: "rounded-full border-2 border-amber-500" }, EDGES[0], { label: "root (own parent)", swatch: "h-2.5 rounded-t-full border-2 border-b-0 border-sky-400" }];
  return (
    <div ref={ref} className="pointer-events-none absolute bottom-4 right-4 z-10 hidden flex-col gap-1 rounded-lg border border-slate-800 bg-slate-900/85 px-2.5 py-2 font-mono text-[10px] text-slate-400 shadow-lg backdrop-blur md:flex">
      {items.map((item) => (
        <div key={item.label} className="flex items-center gap-2">
          <span className={`inline-block w-4 ${item.swatch.includes("h-") ? "" : "h-3 rounded-sm"} ${item.swatch}`} />
          <span>{item.label}</span>
        </div>
      ))}
    </div>
  );
}
