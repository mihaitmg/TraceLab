/**
 * Timeline scrubber drawn over two tracks of the whole recording: the call depth and,
 * under it, the tracked heap usage (live bytes in emerald, leaked bytes in orange from the
 * same baseline, a short orange tick at every step that reported a leak). A red tick
 * crosses both tracks at every stop that arrives at a breakpoint. A recording window adds
 * hatched caps for the runs it fast-forwarded before the first and after the last step.
 */
import { useMemo } from "react";
import { traceStore, useTrace } from "../../session/traceStore";
import { formatBytes } from "../audit/auditModel";
import { useBreakpointHits } from "./breakpointActions";
import { depthProfile, STRIP_HEIGHT } from "./depthProfile";
import { HEAP_STRIP_HEIGHT, heapProfile } from "./heapProfile";
import { hitTicks, leakSteps } from "./timelineMarks";
import { windowEdges } from "./windowModel";

export const LEAD_IN_TITLE = "Fast-forwarded from the start of main; the heap ledger was replayed exactly";
export const TAIL_TITLE = "Fast-forwarded after the window's stop to the end of the program";

function FastForwardCap({ title, side }: { title: string; side: "lead-in" | "tail" }) {
  return (
    <span
      role="img"
      aria-label={title}
      title={title}
      data-cap={side}
      className="tl-ff-cap h-6 w-3 shrink-0 self-center rounded-sm border border-violet-400/40"
      style={{ backgroundImage: "repeating-linear-gradient(135deg, rgb(167 139 250 / 0.55) 0 2px, transparent 2px 5px)" }}
    />
  );
}

/** Live and leaked areas: emerald-500 / orange-600, a pair validated for CVD separation on the panel. */
const LIVE_FILL = "#10b981";
const LEAK_FILL = "#ea580c";
const LEAK_TICK = 4;

export function Timeline() {
  const frames = useTrace((s) => s.frames);
  const cursor = useTrace((s) => s.cursor);
  const profile = useMemo(() => depthProfile(frames.map((f) => f.call_stack.length)), [frames]);
  const heap = useMemo(() => heapProfile(frames.map((f) => (f as { heap?: (typeof f)["heap"] }).heap ?? null)), [frames]);
  const leakTicks = useMemo(() => hitTicks(leakSteps(frames), frames.length), [frames]);
  const hits = useBreakpointHits();
  const ticks = useMemo(() => hitTicks(hits, frames.length), [hits, frames.length]);
  const max = Math.max(0, frames.length - 1);
  const completion = useTrace((s) => s.completion);
  const edges = useMemo(() => windowEdges(frames, completion), [frames, completion]);

  const breakpointTicks = (height: number) =>
    ticks.map((x) => <line key={x} className="tl-bp-tick" x1={x} x2={x} y1={0} y2={height} stroke="#ef4444" strokeWidth="2" vectorEffect="non-scaling-stroke" />);

  return (
    <div className="flex min-w-0 flex-1 items-stretch gap-1">
      {edges.fastForwardedBefore && <FastForwardCap side="lead-in" title={LEAD_IN_TITLE} />}
      <div className="relative h-8 flex-1">
        <div className="pointer-events-none absolute inset-x-0 top-0.5 flex flex-col">
          <svg width="100%" height={STRIP_HEIGHT} viewBox={`0 0 1000 ${STRIP_HEIGHT}`} preserveAspectRatio="none" aria-hidden>
            {profile && <polygon points={profile} fill="rgb(56 189 248 / 0.16)" stroke="rgb(56 189 248 / 0.5)" strokeWidth="1" vectorEffect="non-scaling-stroke" />}
            {breakpointTicks(STRIP_HEIGHT)}
          </svg>
          {heap && (
            <svg role="img" aria-label={`Heap usage, peak ${formatBytes(heap.peakBytes)}`} width="100%" height={HEAP_STRIP_HEIGHT} viewBox={`0 0 1000 ${HEAP_STRIP_HEIGHT}`} preserveAspectRatio="none">
              <title>{`Tracked heap bytes per step (peak ${formatBytes(heap.peakBytes)}); orange: leaked`}</title>
              <polygon points={heap.live} fill={LIVE_FILL} fillOpacity="0.35" stroke={LIVE_FILL} strokeOpacity="0.8" strokeWidth="1" vectorEffect="non-scaling-stroke" />
              <polygon points={heap.leaked} fill={LEAK_FILL} fillOpacity="0.75" />
              {leakTicks.map((x) => (
                <line key={x} className="tl-leak-tick" x1={x} x2={x} y1={0} y2={LEAK_TICK} stroke="#fb923c" strokeWidth="2" vectorEffect="non-scaling-stroke" />
              ))}
              {breakpointTicks(HEAP_STRIP_HEIGHT)}
            </svg>
          )}
      </div>
      <input
        type="range"
        className="tl-timeline relative h-8 w-full cursor-pointer disabled:cursor-not-allowed"
        aria-label="Timeline: recorded step"
        min={0}
        max={max}
        value={frames.length > 0 ? cursor : 0}
        disabled={frames.length === 0}
        onChange={(e) => {
          traceStore.getState().seek(Number(e.target.value));
        }}
      />
      </div>
      {edges.fastForwardedAfter && <FastForwardCap side="tail" title={TAIL_TITLE} />}
    </div>
  );
}
