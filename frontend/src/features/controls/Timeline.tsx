/**
 * Timeline scrubber drawn over a call-depth profile of the whole recording, with a red
 * tick at every stop that arrives at a breakpoint.
 */
import { useMemo } from "react";
import { traceStore, useTrace } from "../../session/traceStore";
import { useBreakpointHits } from "./breakpointActions";
import { depthProfile, STRIP_HEIGHT } from "./depthProfile";
import { hitTicks } from "./timelineMarks";

export function Timeline() {
  const frames = useTrace((s) => s.frames);
  const cursor = useTrace((s) => s.cursor);
  const profile = useMemo(() => depthProfile(frames.map((f) => f.call_stack.length)), [frames]);
  const hits = useBreakpointHits();
  const ticks = useMemo(() => hitTicks(hits, frames.length), [hits, frames.length]);
  const max = Math.max(0, frames.length - 1);

  return (
    <div className="relative h-6 flex-1">
      <svg
        className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2"
        width="100%"
        height={STRIP_HEIGHT}
        viewBox={`0 0 1000 ${STRIP_HEIGHT}`}
        preserveAspectRatio="none"
        aria-hidden
      >
        {profile && <polygon points={profile} fill="rgb(56 189 248 / 0.16)" stroke="rgb(56 189 248 / 0.5)" strokeWidth="1" vectorEffect="non-scaling-stroke" />}
        {ticks.map((x) => (
          <line key={x} className="tl-bp-tick" x1={x} x2={x} y1={0} y2={STRIP_HEIGHT} stroke="#ef4444" strokeWidth="2" vectorEffect="non-scaling-stroke" />
        ))}
      </svg>
      <input
        type="range"
        className="tl-timeline relative h-6 w-full cursor-pointer disabled:cursor-not-allowed"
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
  );
}
