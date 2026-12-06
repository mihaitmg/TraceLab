/**
 * TraceLab shell: editor and program I/O on the left, visualizers and the frame
 * inspector on the right, debugger controls across the top.
 */
import { Lock, PencilLine } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { editorMarkers } from "./features/audit/auditModel";
import { continueToNextBreakpoint, reverseContinueToBreakpoint, runToCursor, toggleBreakpointAtCursor } from "./features/controls/breakpointActions";
import { ExecutionBar } from "./features/controls/ExecutionBar";
import { loadDemoPreset } from "./features/demo/demoLoader";
import { type ShortcutAction, useGlobalShortcuts } from "./features/controls/shortcuts";
import { CodeEditor } from "./features/editor/CodeEditor";
import { useEditorOverlays } from "./features/editor/useEditorOverlays";
import { Inspector } from "./features/inspector/Inspector";
import { IoDrawer } from "./features/io/IoDrawer";
import { memoryWarnings, safetyMarkers } from "./features/safety/memorySafety";
import { MemoryWarningBanner } from "./features/safety/MemoryWarningBanner";
import { FailureBanner } from "./features/shell/FailureBanner";
import { PresetPicker } from "./features/shell/PresetPicker";
import { Splitter } from "./features/shell/Splitter";
import { StatusPill } from "./features/shell/StatusPill";
import { VisualizerPanel } from "./features/visualizer/VisualizerPanel";
import { IS_DEMO_MODE } from "./lib/demoMode";
import { isStale, useAudit } from "./session/auditStore";
import { linesInFile } from "./session/breakpoints";
import { editorStore } from "./session/editorStore";
import { selectCurrentFrame, selectIsLive, selectPreviousFrame, traceStore, useTrace } from "./session/traceStore";
import { useWorkspace, workspaceStore } from "./session/workspaceStore";

const LOCKED_MESSAGE = "A trace is loaded for this source. Click “Edit source” to change the code (this clears the trace).";

function runCurrentProgram() {
  const { code, stdin } = workspaceStore.getState();
  traceStore.getState().run(code, stdin);
}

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
  const code = useWorkspace((s) => s.code);
  const presetId = useWorkspace((s) => s.presetId);
  const stdin = useWorkspace((s) => s.stdin);
  const sourceName = useWorkspace((s) => s.sourceName);
  const breakpoints = useWorkspace((s) => s.breakpoints);
  const auditResult = useAudit((s) => s.result);
  const auditSource = useAudit((s) => s.source);
  const frame = useTrace(selectCurrentFrame);
  const previous = useTrace(selectPreviousFrame);
  const live = useTrace(selectIsLive);
  const hasTrace = useTrace((s) => s.frames.length > 0 || s.status === "connecting" || s.status === "streaming");
  const [split, setSplit] = useState(0.42);

  useGlobalShortcuts(dispatchShortcut);

  // Diagnostics are drawn only while the editor still holds the audited source.
  const auditMarkers = useMemo(
    () => (auditResult && !isStale({ source: auditSource }, code, stdin) ? editorMarkers(auditResult.errors) : []),
    [auditResult, auditSource, code, stdin],
  );

  // Live memory-safety warnings belong to the step shown: the line that just executed.
  const warnings = memoryWarnings(frame);
  const liveMarkers = useMemo(() => safetyMarkers(warnings), [warnings]);

  const overlays = useEditorOverlays(code, sourceName);
  const bufferBreakpoints = useMemo(() => linesInFile(breakpoints, sourceName), [breakpoints, sourceName]);
  const onBreakpointsChange = useCallback(
    (lines: number[]) => {
      workspaceStore.getState().setBreakpointLines(sourceName, lines);
    },
    [sourceName],
  );
  const onCursorLine = useCallback(
    (line: number) => {
      editorStore.getState().setCursor({ file: sourceName, line });
    },
    [sourceName],
  );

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
        <div className="ml-auto">
          <StatusPill />
        </div>
      </header>

      <FailureBanner />
      <ExecutionBar onRun={runCurrentProgram} />

      <main className="flex min-h-0 flex-1">
        <section className="relative flex min-w-0 flex-col" style={{ width: `${String(split * 100)}%` }}>
          <div className="relative min-h-0 flex-1">
            <CodeEditor
              code={code}
              sourceName={sourceName}
              onChange={(next) => { workspaceStore.getState().setCode(next); }}
              activeLine={frame?.line ?? null}
              previousLine={previous?.line ?? null}
              readOnly={hasTrace}
              readOnlyMessage={LOCKED_MESSAGE}
              onShortcut={dispatchShortcut}
              breakpoints={bufferBreakpoints}
              onBreakpointsChange={onBreakpointsChange}
              onCursorLine={onCursorLine}
              heat={overlays.heat}
              unreached={overlays.unreached}
              inlineValue={overlays.inlineValue}
              resolveHover={overlays.resolveHover}
              auditMarkers={auditMarkers}
              safetyMarkers={liveMarkers}
            />
            <MemoryWarningBanner />
            {hasTrace && (
              <div className="pointer-events-none absolute right-3 top-2 z-10 flex items-center gap-2">
                <span className="flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900/90 px-2 py-1 text-[11px] text-slate-400">
                  <Lock className="size-3" /> Replay
                </span>
                <button
                  type="button"
                  disabled={live}
                  onClick={() => { traceStore.getState().reset(); }}
                  className="pointer-events-auto flex cursor-pointer items-center gap-1 rounded-md border border-sky-600/60 bg-sky-950/90 px-2 py-1 text-[11px] font-semibold text-sky-200 hover:bg-sky-900 disabled:pointer-events-none disabled:opacity-40"
                  title="Unlock the editor (clears the recorded trace)"
                >
                  <PencilLine className="size-3" /> Edit source
                </button>
              </div>
            )}
          </div>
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
