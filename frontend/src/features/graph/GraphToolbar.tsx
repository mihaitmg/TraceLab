/** View toggle (logical / physical), topology chip, zoom buttons and the split Re-Layout button. */
import { Check, ChevronDown, Cpu, Minus, Network, Plus, RotateCcw } from "lucide-react";
import { useRef, useState, type Ref } from "react";
import { onRovingKeyDown, rovingTabIndex } from "../../components/rovingFocus";
import { useDismiss } from "../../components/useDismiss";
import { cn } from "../../lib/cn";
import type { ViewMode } from "./graphModel";
import { LAYOUT_MODES, type LayoutMode } from "./layouts";
import { TOPOLOGY_LABELS, type TopologyKind } from "./topology";

export interface GraphToolbarProps {
  view: ViewMode;
  canProject: boolean;
  onView: (view: ViewMode) => void;
  topology: TopologyKind;
  layoutMode: LayoutMode;
  onLayoutMode: (mode: LayoutMode) => void;
  onRelayout: () => void;
  onZoom: (direction: "in" | "out") => void;
  /** The toolbar's box: the canvas keeps graph content clear of it. */
  ref?: Ref<HTMLDivElement>;
}

export function GraphToolbar({ view, canProject, onView, topology, layoutMode, onLayoutMode, onRelayout, onZoom, ref }: GraphToolbarProps) {
  return (
    <div ref={ref} className="pointer-events-none absolute inset-x-3 top-3 z-20 flex flex-wrap items-center justify-between gap-2">
      <div className="pointer-events-auto flex items-center gap-2">
        <div role="radiogroup" aria-label="Graph view" onKeyDown={onRovingKeyDown} className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-900/95 p-1 shadow-lg backdrop-blur">
          <ViewButton
            active={view === "logical"}
            disabled={!canProject}
            onClick={() => {
              onView("logical");
            }}
            icon={<Network className="size-3.5" />}
            label="Logical Graph (Topology)"
            title={canProject ? "Mathematical graph G = (V, E) projected by the backend" : "Available when the backend detects an adjacency list, a vertex table or a parent-index forest"}
          />
          <ViewButton
            active={view === "physical"}
            onClick={() => {
              onView("physical");
            }}
            icon={<Cpu className="size-3.5" />}
            label="Physical Memory (Pointers)"
            title="Heap struct cards, NULL grounds and freed blocks"
          />
        </div>
        {topology !== "empty" && (
          <span className="rounded-md border border-slate-700 bg-slate-900/90 px-2 py-1 font-mono text-[10px] font-semibold text-slate-300" title="Detected from pointer structure">
            {TOPOLOGY_LABELS[topology]}
          </span>
        )}
      </div>
      <div className="pointer-events-auto flex items-center gap-2">
        <div className="inline-flex items-stretch overflow-hidden rounded-lg border border-slate-700 bg-slate-900/95 shadow-lg" role="group" aria-label="Zoom">
          <ZoomButton
            label="Zoom out"
            icon={<Minus className="size-3.5" />}
            onClick={() => {
              onZoom("out");
            }}
          />
          <ZoomButton
            label="Zoom in"
            icon={<Plus className="size-3.5" />}
            onClick={() => {
              onZoom("in");
            }}
            divided
          />
        </div>
        <LayoutMenu mode={layoutMode} onMode={onLayoutMode} onRelayout={onRelayout} />
      </div>
    </div>
  );
}

function ZoomButton({ label, icon, onClick, divided = false }: { label: string; icon: React.ReactNode; onClick: () => void; divided?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className={cn("flex w-8 cursor-pointer items-center justify-center py-1.5 text-slate-300 transition-colors hover:bg-slate-800 hover:text-white", divided && "border-l border-slate-700")}
    >
      {icon}
    </button>
  );
}

function ViewButton({ active, disabled = false, onClick, icon, label, title }: { active: boolean; disabled?: boolean; onClick: () => void; icon: React.ReactNode; label: string; title: string }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={active}
      tabIndex={rovingTabIndex(active)}
      disabled={disabled}
      onClick={onClick}
      title={title}
      className={cn(
        "flex cursor-pointer items-center gap-1.5 rounded-md px-2.5 py-1 font-mono text-xs font-semibold transition-colors",
        active ? "bg-sky-700 text-white shadow-sm" : "text-slate-400 hover:bg-slate-800 hover:text-slate-200",
        "disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent",
      )}
    >
      {icon}
      <span>{label}</span>
    </button>
  );
}

function LayoutMenu({ mode, onMode, onRelayout }: { mode: LayoutMode; onMode: (mode: LayoutMode) => void; onRelayout: () => void }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const current = LAYOUT_MODES.find((m) => m.mode === mode) ?? LAYOUT_MODES[0];

  useDismiss(rootRef, open, () => {
    setOpen(false);
  });

  return (
    <div ref={rootRef} className="pointer-events-auto relative">
      <div className="inline-flex items-stretch overflow-hidden rounded-lg border border-slate-700 bg-slate-900/95 shadow-lg">
        <button
          type="button"
          onClick={() => {
            setOpen(false);
            onRelayout();
          }}
          className="flex cursor-pointer items-center gap-1.5 px-3 py-1.5 font-mono text-xs text-slate-200 transition-colors hover:bg-slate-800"
          title="Re-run the layout and fit the graph to the viewport"
        >
          <RotateCcw className="size-3.5 shrink-0 text-sky-400" />
          <span>Re-Layout / Center</span>
          <span className={cn("ml-1 rounded border px-1.5 text-[10px] font-bold", mode === "auto" ? "border-slate-700 bg-slate-800/90 text-slate-300" : "border-sky-500/40 bg-sky-500/20 text-sky-300")}>
            {current?.tag}
          </span>
        </button>
        <button
          type="button"
          onClick={() => {
            setOpen((v) => !v);
          }}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-label="Choose layout"
          title="Override the automatic layout"
          className="flex cursor-pointer items-center justify-center border-l border-slate-700 px-2 text-slate-300 transition-colors hover:bg-slate-800 hover:text-white"
        >
          <ChevronDown className={cn("size-3.5 transition-transform duration-150", open && "rotate-180 text-sky-400")} />
        </button>
      </div>
      {open && (
        <div role="menu" className="absolute right-0 top-full z-30 mt-1.5 w-52 rounded-xl border border-slate-700 bg-slate-900/95 py-1.5 shadow-2xl backdrop-blur">
          <div className="mb-1 border-b border-slate-800/80 px-3 py-1 font-mono text-[10px] uppercase tracking-wider text-slate-400">Layout algorithm</div>
          {LAYOUT_MODES.map((option) => {
            const selected = option.mode === mode;
            return (
              <button
                key={option.mode}
                type="button"
                role="menuitemradio"
                aria-checked={selected}
                onClick={() => {
                  setOpen(false);
                  onMode(option.mode);
                }}
                className={cn(
                  "flex w-full cursor-pointer items-center justify-between px-3 py-1.5 text-left font-mono text-xs transition-colors",
                  selected ? "bg-sky-600/20 font-bold text-sky-300" : "text-slate-300 hover:bg-slate-800 hover:text-white",
                )}
              >
                <span>{option.label}</span>
                {selected && <Check className="size-3.5 shrink-0 text-sky-400" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
