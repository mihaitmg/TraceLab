/**
 * Run/stop, debugger stepping over the recorded trace, auto-play speed and the
 * timeline scrubber with a call-depth strip.
 */
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  CornerDownRight,
  Gauge,
  Loader2,
  Pause,
  Play,
  RotateCcw,
  SkipBack,
  Square,
} from "lucide-react";
import type { TraceMode } from "../../api/contracts";
import { IconButton } from "../../components/IconButton";
import { cn } from "../../lib/cn";
import { MAX_SPEED_MS, MIN_SPEED_MS, selectIsLive, traceStore, useTrace } from "../../session/traceStore";
import { shortcutLabel } from "./shortcuts";
import { Timeline } from "./Timeline";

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
  const actions = traceStore.getState();

  const hasFrames = frameCount > 0;
  const atStart = cursor <= 0;
  const atEnd = cursor >= frameCount - 1;

  return (
    <div className="shrink-0 border-b border-line bg-panel">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        {live ? (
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

        <label className="flex h-8 items-center gap-1.5 rounded-md border border-slate-700/80 bg-slate-900 px-2 text-xs text-slate-400" title="Granularity the backend records: step into user functions, or treat each call as one step">
          <span className="hidden sm:inline">Trace</span>
          <select
            className="cursor-pointer bg-transparent font-mono text-slate-200 outline-none disabled:cursor-not-allowed"
            value={traceMode}
            disabled={live}
            onChange={(e) => {
              actions.setTraceMode(e.target.value as TraceMode);
            }}
          >
            <option value="into">into calls</option>
            <option value="over">over calls</option>
          </select>
        </label>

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
        </div>

        <div className="ml-auto flex items-center gap-3">
          <label className="flex h-8 items-center gap-2 rounded-md border border-line bg-canvas/60 px-2.5" title={`Auto-play interval (${MIN_SPEED_MS}–${MAX_SPEED_MS} ms per step)`}>
            <Gauge className="size-3.5 text-slate-400" />
            <input
              type="range"
              className="tl-range w-24 cursor-pointer"
              aria-label="Auto-play interval in milliseconds per step"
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
        <span className="whitespace-nowrap font-mono text-[11px] text-slate-400">
          Step <strong className="text-sky-300">{hasFrames ? cursor + 1 : 0}</strong> / {frameCount}
          {live && <span className="ml-1 text-slate-500">(recording…)</span>}
        </span>
        <Timeline />
      </div>
    </div>
  );
}
