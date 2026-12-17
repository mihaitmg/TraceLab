/**
 * The editor pane: the code editor with its trace overlays, heat strip and diagnostics,
 * the corner controls and the memory warning banner. It subscribes to the recording
 * itself, so frames streaming in re-render this pane and not the whole shell.
 */
import { useCallback, useMemo } from "react";
import { IS_DEMO_MODE } from "../../lib/demoMode";
import { isStale, useAudit } from "../../session/auditStore";
import { linesInFile } from "../../session/breakpoints";
import { editorStore } from "../../session/editorStore";
import { selectCurrentFrame, selectIsLive, selectPreviousFrame, traceStore, useTrace } from "../../session/traceStore";
import { useWorkspace, workspaceStore } from "../../session/workspaceStore";
import { editorMarkers } from "../audit/auditModel";
import type { ShortcutAction } from "../controls/shortcuts";
import { DEMO_READ_ONLY_MESSAGE } from "../demo/demoCopy";
import { memoryWarnings, safetyMarkers } from "../safety/memorySafety";
import { MemoryWarningBanner } from "../safety/MemoryWarningBanner";
import { CodeEditor } from "./CodeEditor";
import { EditorCorner } from "./EditorCorner";
import { useEditorOverlays } from "./useEditorOverlays";
import { useHeatSources } from "./useHeatSources";

const LOCKED_MESSAGE = "A trace is loaded for this source. Click “Edit source” to change the code (this clears the trace).";

const setCode = (next: string) => {
  workspaceStore.getState().setCode(next);
};
const editSource = () => {
  traceStore.getState().reset();
};

export function EditorPane({ onShortcut }: { onShortcut: (action: ShortcutAction) => void }) {
  const code = useWorkspace((s) => s.code);
  const stdin = useWorkspace((s) => s.stdin);
  const sourceName = useWorkspace((s) => s.sourceName);
  const breakpoints = useWorkspace((s) => s.breakpoints);
  const auditResult = useAudit((s) => s.result);
  const auditSource = useAudit((s) => s.source);
  const frame = useTrace(selectCurrentFrame);
  const previous = useTrace(selectPreviousFrame);
  const live = useTrace(selectIsLive);
  const hasTrace = useTrace((s) => s.frames.length > 0 || s.status === "connecting" || s.status === "streaming");

  // Diagnostics are drawn only while the editor still holds the audited source.
  const auditMarkers = useMemo(
    () => (auditResult && !isStale({ source: auditSource }, code, stdin) ? editorMarkers(auditResult.errors) : []),
    [auditResult, auditSource, code, stdin],
  );

  // Live memory-safety warnings belong to the step shown: the line that just executed.
  const warnings = memoryWarnings(frame);
  const liveMarkers = useMemo(() => safetyMarkers(warnings), [warnings]);

  // Steps, allocation or CPU heat: on-demand sources only for a report of the code on screen.
  const heatSources = useHeatSources(code, stdin, sourceName);
  const execution = heatSources.source === "execution";
  const overlays = useEditorOverlays(code, sourceName, execution);
  const heat = execution ? overlays.heat : heatSources.cells;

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

  return (
    <div className="relative min-h-0 flex-1">
      <CodeEditor
        code={code}
        sourceName={sourceName}
        onChange={setCode}
        activeLine={frame?.line ?? null}
        previousLine={previous?.line ?? null}
        readOnly={hasTrace || IS_DEMO_MODE}
        readOnlyMessage={IS_DEMO_MODE ? DEMO_READ_ONLY_MESSAGE : LOCKED_MESSAGE}
        onShortcut={onShortcut}
        breakpoints={bufferBreakpoints}
        onBreakpointsChange={onBreakpointsChange}
        onCursorLine={onCursorLine}
        heat={heat}
        unreached={overlays.unreached}
        inlineValue={overlays.inlineValue}
        resolveHover={overlays.resolveHover}
        auditMarkers={auditMarkers}
        safetyMarkers={liveMarkers}
      />
      <EditorCorner heat={heatSources.toggle} replay={hasTrace ? { live, onEdit: editSource } : null} />
      <MemoryWarningBanner />
    </div>
  );
}
