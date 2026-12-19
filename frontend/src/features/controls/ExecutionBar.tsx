/**
 * Run/stop, the trace granularity and recording window, debugger stepping and breakpoint
 * navigation over the recorded trace, recording export / import, report export, auto-play speed, the heap readout and the timeline scrubber with its
 * call-depth and heap usage strips.
 */
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  CircleDot,
  CornerDownRight,
  FastForward,
  Gauge,
  Loader2,
  Pause,
  Play,
  Rewind,
  RotateCcw,
  SkipBack,
  Square,
  TextCursorInput,
  X,
} from "lucide-react";
import { useMemo } from "react";
import type { TraceMode } from "../../api/contracts";
import { Dropdown } from "../../components/Dropdown";
import type { DropdownOption } from "../../components/dropdownOptions";
import { IconButton } from "../../components/IconButton";
import { cn } from "../../lib/cn";
import { IS_DEMO_MODE } from "../../lib/demoMode";
import { useEditorRequests } from "../../session/editorStore";
import { MAX_SPEED_MS, MIN_SPEED_MS, selectIsLive, traceStore, useTrace } from "../../session/traceStore";
import { useWorkspace, workspaceStore } from "../../session/workspaceStore";
import { DEMO_TRACE_MODE_HINT } from "../demo/demoCopy";
import { DemoRunSlot } from "../demo/DemoRunSlot";
import { RecordingMenu } from "../recording/RecordingMenu";
import { ExportReportButton } from "../report/ui/ExportReportButton";
import { continueToNextBreakpoint, reverseContinueToBreakpoint, runToCursor, runToCursorState, useBreakpointHits } from "./breakpointActions";
import { HeapReadout } from "./HeapReadout";
import { RecordingWindowControl } from "./RecordingWindowControl";
import { shortcutLabel } from "./shortcuts";
import { Timeline } from "./Timeline";

const TRACE_MODES: readonly DropdownOption<TraceMode>[] = [
  { value: "into", label: "into calls", hint: "Step into user functions" },
  { value: "over", label: "over calls", hint: "Each call is one step" },
];

export interface ExecutionBarProps {
  onRun: () => void;
}

export function ExecutionBar({ onRun }: ExecutionBarProps) {
  const status = useTrace((s) => s.status);
  const live = useTrace(selectIsLive);
  const frameCount = useTrace((s) => s.frames.length);
  const cursor = useTrace((s) => s.cursor);
  const playing = useTrace((s) => s.playing);
  const speedMs = useTrace((s) => s.speedMs);
  const traceMode = useTrace((s) => s.traceMode);
  const frames = useTrace((s) => s.frames);
  const breakpointCount = useWorkspace((s) => s.breakpoints.length);
  const sourceName = useWorkspace((s) => s.sourceName);
  const caret = useEditorRequests((s) => s.cursor);
  const hits = useBreakpointHits();
  const runToState = useMemo(() => runToCursorState(frames, cursor, caret, sourceName), [frames, cursor, caret, sourceName]);
  const actions = traceStore.getState();

  const hasFrames = frameCount > 0;
  const atStart = cursor <= 0;
  const atEnd = cursor >= frameCount - 1;

  const traceModeControl = (
    <Dropdown
      className="w-40"
      label="Trace granularity"
      caption="Trace"
      title={IS_DEMO_MODE ? DEMO_TRACE_MODE_HINT : "Granularity the backend records: step into user functions, or treat each call as one step"}
      value={traceMode}
      options={TRACE_MODES}
      disabled={live || IS_DEMO_MODE}
      valueClassName="font-mono"
      onChange={actions.setTraceMode}
    />
  );

  return (
    <div className="shrink-0 border-b border-line bg-panel">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        {IS_DEMO_MODE ? (
          <DemoRunSlot />
        ) : live ? (
          <IconButton
            tone="danger"
            showLabel
            label={status === "connecting" ? "Connecting…" : "Stop"}
            icon={status === "connecting" ? <Loader2 className="size-3.5 animate-spin" /> : <Square className="size-3.5" />}
            onClick={actions.cancel}
          />
        ) : (
          <IconButton
            tone="primary"
            showLabel
            label={hasFrames ? "Re-run" : "Run"}
            shortcut={shortcutLabel("run")}
            icon={hasFrames ? <RotateCcw className="size-3.5" /> : <Play className="size-3.5" />}
            onClick={onRun}
          />
        )}

        {IS_DEMO_MODE ? (
          <span className="inline-flex" title={DEMO_TRACE_MODE_HINT}>
            {traceModeControl}
          </span>
        ) : (
          traceModeControl
        )}
        <RecordingWindowControl disabled={live} />

        <div className="mx-1 h-5 w-px bg-line" />

        <div className="flex items-center gap-1">
          <IconButton label="Step back" shortcut={shortcutLabel("stepBack")} icon={<SkipBack className="size-4" />} disabled={!hasFrames || atStart} onClick={actions.stepBack} />
          {playing ? (
            <IconButton tone="warning" label="Pause" shortcut={shortcutLabel("togglePlay")} icon={<Pause className="size-4" />} onClick={actions.pause} />
          ) : (
            <IconButton tone="success" label="Play" shortcut={shortcutLabel("togglePlay")} icon={<Play className="size-4" />} disabled={!hasFrames} onClick={actions.play} />
          )}
          <IconButton
            showLabel
            label="Step into"
            shortcut={shortcutLabel("stepInto")}
            icon={<ArrowDownToLine className="size-4" />}
            disabled={!hasFrames || (atEnd && !live)}
            onClick={actions.stepInto}
          />
          <IconButton
            showLabel
            label="Step over"
            shortcut={shortcutLabel("stepOver")}
            icon={<CornerDownRight className="size-4" />}
            disabled={!hasFrames || (atEnd && !live)}
            onClick={actions.stepOver}
          />
          <IconButton
            label="Step out"
            shortcut={shortcutLabel("stepOut")}
            icon={<ArrowUpFromLine className="size-4" />}
            disabled={!hasFrames || (atEnd && !live)}
            onClick={actions.stepOut}
          />
          <div className="mx-1 h-5 w-px bg-line" />
          <IconButton
            label="Reverse continue"
            shortcut={shortcutLabel("reverseContinue")}
            icon={<Rewind className="size-4" />}
            disabled={!hasFrames || breakpointCount === 0 || atStart}
            onClick={reverseContinueToBreakpoint}
          />
          <IconButton
            showLabel
            label="Continue"
            shortcut={shortcutLabel("continue")}
            icon={<FastForward className="size-4" />}
            disabled={!hasFrames || breakpointCount === 0 || (atEnd && !live)}
            onClick={continueToNextBreakpoint}
          />
          {/* A disabled button gets no pointer events: the wrapper shows why on hover. */}
          <span className="inline-flex" title={runToState.enabled ? undefined : runToState.title}>
            <IconButton
              label="Run to cursor"
              shortcut={shortcutLabel("runToCursor")}
              icon={<TextCursorInput className="size-4" />}
              title={runToState.title}
              disabled={!runToState.enabled}
              onClick={() => {
                runToCursor();
              }}
            />
          </span>
        </div>

        {breakpointCount > 0 && (
          <span className="flex h-8 items-center gap-1.5 rounded-md border border-red-500/40 bg-red-950/40 pl-2 pr-1 font-mono text-[11px] text-red-200">
            <CircleDot className="size-3.5 text-red-400" />
            {breakpointCount} {breakpointCount === 1 ? "breakpoint" : "breakpoints"}
            {hasFrames && ` · ${String(hits.length)} ${hits.length === 1 ? "hit" : "hits"}`}
            <button
              type="button"
              aria-label="Clear all breakpoints"
              title="Clear all breakpoints"
              className="ml-0.5 inline-flex size-5 cursor-pointer items-center justify-center rounded text-red-300 hover:bg-red-900/60"
              onClick={() => {
                workspaceStore.getState().clearBreakpoints();
              }}
            >
              <X className="size-3" />
            </button>
          </span>
        )}

        <div className="ml-auto flex items-center gap-3">
          <RecordingMenu />
          <ExportReportButton />
          <label className="flex h-8 items-center gap-2 rounded-md border border-line bg-canvas/60 px-2.5" title={`Auto-play interval (${MIN_SPEED_MS}–${MAX_SPEED_MS} ms per step)`}>
            <Gauge className="size-3.5 text-slate-400" />
            <input
              type="range"
              className="tl-range w-24 cursor-pointer"
              aria-label="Auto-play interval in milliseconds per step"
              // The position is reversed; announce the interval itself.
              aria-valuetext={`${String(speedMs)} ms per step`}
              min={MIN_SPEED_MS}
              max={MAX_SPEED_MS}
              step={10}
              // Slider reads left = slow, right = fast.
              value={MAX_SPEED_MS + MIN_SPEED_MS - speedMs}
              onChange={(e) => {
                actions.setSpeed(MAX_SPEED_MS + MIN_SPEED_MS - Number(e.target.value));
              }}
            />
            <span className="w-14 text-right font-mono text-[11px] text-slate-300">{speedMs} ms</span>
          </label>
        </div>
      </div>

      <div className={cn("flex items-center gap-3 border-t border-line/60 px-3 py-1.5", !hasFrames && "opacity-60")}>
        <span className="whitespace-nowrap font-mono text-[11px] tabular-nums text-slate-400">
          {/* Room for every digit of the step count, so the timeline's left edge holds still while stepping. */}
          Step <strong className="inline-block text-right text-sky-300" style={{ width: `${String(frameCount).length}ch` }}>{hasFrames ? cursor + 1 : 0}</strong> / {frameCount}
          {live && <span className="ml-1 text-slate-500">(recording…)</span>}
        </span>
        <Timeline />
        {/* Fixed per breakpoint: a longer readout must never resize the timeline under a dragging
            pointer, and narrower viewports still leave the timeline most of the row. */}
        <div data-testid="heap-readout-slot" className="flex w-48 shrink-0 md:w-72 lg:w-[400px]">
          <HeapReadout />
        </div>
      </div>
    </div>
  );
}
