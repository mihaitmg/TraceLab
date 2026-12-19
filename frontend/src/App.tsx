/**
 * TraceLab shell: editor and program I/O on the left, visualizers and the frame
 * inspector on the right, debugger controls across the top. Below the `lg` breakpoint
 * the frame inspector is a drawer over the visualizers, opened from the header.
 */
import { Layers } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { IconButton } from "./components/IconButton";
import { useEscapeKey } from "./components/useDismiss";
import { continueToNextBreakpoint, reverseContinueToBreakpoint, runToCursor, toggleBreakpointAtCursor } from "./features/controls/breakpointActions";
import { ExecutionBar } from "./features/controls/ExecutionBar";
import { runCurrentProgram } from "./features/controls/runProgram";
import { DemoBadge } from "./features/demo/DemoBadge";
import { loadDemoPreset } from "./features/demo/demoLoader";
import { type ShortcutAction, useGlobalShortcuts } from "./features/controls/shortcuts";
import { EditorPane } from "./features/editor/EditorPane";
import { Inspector } from "./features/inspector/Inspector";
import { IoDrawer } from "./features/io/IoDrawer";
import { FailureBanner } from "./features/shell/FailureBanner";
import { WindowNotice } from "./features/controls/WindowNotice";
import { PresetPicker } from "./features/shell/PresetPicker";
import { Splitter } from "./features/shell/Splitter";
import { StatusPill } from "./features/shell/StatusPill";
import { VisualizerPanel } from "./features/visualizer/VisualizerPanel";
import { cn } from "./lib/cn";
import { IS_DEMO_MODE } from "./lib/demoMode";
import { selectIsLive, traceStore, useTrace } from "./session/traceStore";
import { useWorkspace, workspaceStore } from "./session/workspaceStore";

/** Tailwind's `lg` breakpoint, where the frame inspector becomes a column. */
const LG_QUERY = "(min-width: 1024px)";

/** The editor pane's share of the main area, and its bounds. */
const SPLIT = { initial: 0.42, min: 0.25, max: 0.7 } as const;

function dispatchShortcut(action: ShortcutAction) {
  const trace = traceStore.getState();
  switch (action) {
    case "run":
      if (!selectIsLive(trace)) runCurrentProgram();
      return;
    case "stepInto":
      trace.stepInto();
      return;
    case "stepOver":
      trace.stepOver();
      return;
    case "stepOut":
      trace.stepOut();
      return;
    case "stepBack":
      trace.stepBack();
      return;
    case "togglePlay":
      trace.togglePlay();
      return;
    case "continue":
      continueToNextBreakpoint();
      return;
    case "reverseContinue":
      reverseContinueToBreakpoint();
      return;
    case "runToCursor":
      runToCursor();
      return;
    case "toggleBreakpoint":
      toggleBreakpointAtCursor();
      return;
  }
}

export function App() {
  // The shell subscribes to nothing that changes per frame: each pane follows the recording itself.
  const presetId = useWorkspace((s) => s.presetId);
  const live = useTrace(selectIsLive);
  const [split, setSplit] = useState<number>(SPLIT.initial);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const closeInspector = useCallback(() => {
    setInspectorOpen(false);
  }, []);

  useGlobalShortcuts(dispatchShortcut);
  useEscapeKey(inspectorOpen, closeInspector);
  // From lg up the inspector is a column: a drawer left open there would keep its Escape
  // layer and reappear when the window narrows again, so widening closes it.
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const wide = window.matchMedia(LG_QUERY);
    const onChange = (event: { matches: boolean }) => {
      if (event.matches) setInspectorOpen(false);
    };
    wide.addEventListener("change", onChange);
    return () => {
      wide.removeEventListener("change", onChange);
    };
  }, []);

  const loadPreset = (id: string) => {
    if (IS_DEMO_MODE) {
      void loadDemoPreset(id);
      return;
    }
    traceStore.getState().reset();
    workspaceStore.getState().loadPreset(id);
  };

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-canvas text-slate-100">
      <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line bg-panel px-4">
        <div className="flex items-center gap-2">
          <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" className="size-6" />
          <h1 className="font-mono text-sm font-bold tracking-tight text-white">TraceLab</h1>
          <span className="hidden whitespace-nowrap rounded border border-slate-700 bg-slate-800/80 px-1.5 py-0.5 font-mono text-[10px] text-sky-300 lg:inline">
            gcc -g3 -O0 · GDB/MI · DWARF
          </span>
        </div>
        <div className="mx-2 h-5 w-px bg-line" />
        <PresetPicker value={presetId} onSelect={loadPreset} disabled={live} />
        <div className="ml-auto flex items-center gap-2">
          {IS_DEMO_MODE && <DemoBadge />}
          <StatusPill />
          <IconButton
            label="Call stack & locals"
            icon={<Layers className="size-4" />}
            aria-expanded={inspectorOpen}
            aria-controls="frame-inspector"
            className={cn("lg:hidden", inspectorOpen && "border-sky-500/60 text-sky-200")}
            onClick={() => {
              setInspectorOpen((open) => !open);
            }}
          />
        </div>
      </header>

      <FailureBanner />
      <WindowNotice />
      <ExecutionBar onRun={runCurrentProgram} />

      <main className="flex min-h-0 flex-1">
        <section className="relative flex min-w-0 flex-col" style={{ width: `${String(split * 100)}%` }}>
          <EditorPane onShortcut={dispatchShortcut} />
          <IoDrawer />
        </section>

        <Splitter value={split} min={SPLIT.min} max={SPLIT.max} onResize={setSplit} label="Resize editor and visualizer panes" />

        <section className="relative flex min-w-0 flex-1">
          <div className="min-w-0 flex-1">
            <VisualizerPanel />
          </div>
          {/* A column from lg up; below it, a drawer over the visualizers while open. */}
          <div
            id="frame-inspector"
            className={cn(
              "w-72 shrink-0 border-l border-line bg-panel lg:static lg:block lg:shadow-none",
              inspectorOpen ? "absolute inset-y-0 right-0 z-20 shadow-2xl shadow-black/50" : "hidden",
            )}
          >
            <Inspector />
          </div>
        </section>
      </main>
    </div>
  );
}
