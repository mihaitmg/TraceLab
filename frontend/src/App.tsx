/**
 * TraceLab shell: editor and program I/O on the left, visualizers and the frame
 * inspector on the right, debugger controls across the top.
 */
import { useCallback, useState } from "react";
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
import { IS_DEMO_MODE } from "./lib/demoMode";
import { selectIsLive, traceStore, useTrace } from "./session/traceStore";
import { useWorkspace, workspaceStore } from "./session/workspaceStore";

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
  const [split, setSplit] = useState(0.42);

  useGlobalShortcuts(dispatchShortcut);

  const onResize = useCallback((fraction: number) => {
    setSplit(Math.min(0.7, Math.max(0.25, fraction)));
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
          <span className="hidden rounded border border-slate-700 bg-slate-800/80 px-1.5 py-0.5 font-mono text-[10px] text-sky-300 md:inline">
            gcc -g3 -O0 · GDB/MI · DWARF
          </span>
        </div>
        <div className="mx-2 h-5 w-px bg-line" />
        <PresetPicker value={presetId} onSelect={loadPreset} disabled={live} />
        <div className="ml-auto flex items-center gap-2">
          {IS_DEMO_MODE && <DemoBadge />}
          <StatusPill />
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

        <Splitter onResize={onResize} label="Resize editor and visualizer panes" />

        <section className="flex min-w-0 flex-1">
          <div className="min-w-0 flex-1">
            <VisualizerPanel />
          </div>
          <div className="hidden w-72 shrink-0 border-l border-line lg:block">
            <Inspector />
          </div>
        </section>
      </main>
    </div>
  );
}
