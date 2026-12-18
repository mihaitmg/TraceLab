/**
 * What a report says about a recorded trace: the heap over time, the allocator's totals,
 * and the recorded-stop coverage of the source. Pure; every figure comes from the frames
 * and the terminal event, nothing is estimated.
 */
import type { ExecutionSnapshot, HeapStats, RecordingWindow, TerminalEvent, TraceMode } from "../../../api/contracts";
import { lexC } from "../../../lib/cLexer";
import type { LocatedFrame } from "../../../session/navigation";
import type { FileMapper } from "../../../session/sourceFiles";
import { codeBlocks, type LineRange } from "../../editor/codeBlocks";

export const HEAP_CHART_POINTS = 600;

export interface HeapPoint {
  step: number;
  line: number;
  liveBytes: number;
  leakedBytes: number;
}

export interface HeapSeries {
  points: HeapPoint[];
  /**
   * The highest tracked heap and the first step that reached it; `null` without heap stats.
   * `atStop` is false when no recorded stop held it live (it came before the recording
   * window, or inside a stepped-over call), so it is not a point on the live curve.
   */
  peak: { step: number; bytes: number; atStop: boolean } | null;
  exitLiveBytes: number;
  exitLeakedBytes: number;
  downsampled: boolean;
}

type HeapFrame = Pick<ExecutionSnapshot, "step" | "line" | "heap">;

function point(frame: HeapFrame, heap: HeapStats): HeapPoint {
  return { step: frame.step, line: frame.line, liveBytes: heap.live_bytes, leakedBytes: heap.leaked_bytes };
}

/**
 * Live and leaked bytes per stop. A long trace keeps, of each run of `stride` stops, the
 * stop with the most live bytes, so a one-step spike survives the downsampling.
 */
export function heapSeries(frames: readonly HeapFrame[], maxPoints = HEAP_CHART_POINTS): HeapSeries {
  const withHeap = frames.flatMap((frame) => (frame.heap ? [{ frame, heap: frame.heap }] : []));
  const last = withHeap.at(-1);
  if (last === undefined) return { points: [], peak: null, exitLiveBytes: 0, exitLeakedBytes: 0, downsampled: false };

  const stride = Math.max(1, Math.ceil(withHeap.length / Math.max(1, maxPoints)));
  const points: HeapPoint[] = [];
  for (let i = 0; i < withHeap.length; i += stride) {
    let best = withHeap[i];
    for (let k = i + 1; k < Math.min(withHeap.length, i + stride); k++) {
      const candidate = withHeap[k];
      if (candidate && best && candidate.heap.live_bytes > best.heap.live_bytes) best = candidate;
    }
    if (best) points.push(point(best.frame, best.heap));
  }

  let peak: HeapSeries["peak"] = null;
  for (const { frame, heap } of withHeap) {
    const bytes = Math.max(heap.peak_bytes, heap.live_bytes);
    const atStop = heap.live_bytes === bytes;
    // A later stop that holds an off-curve peak's bytes puts the peak back on the curve.
    if (peak === null || bytes > peak.bytes || (!peak.atStop && atStop && bytes === peak.bytes)) peak = { step: frame.step, bytes, atStop };
  }
  return {
    points,
    peak: peak !== null && peak.bytes > 0 ? peak : null,
    exitLiveBytes: last.heap.live_bytes,
    exitLeakedBytes: last.heap.leaked_bytes,
    downsampled: stride > 1,
  };
}

export interface AllocatorStats {
  totalAllocs: number;
  totalFrees: number;
  totalBytes: number;
  avgBlockBytes: number | null;
  /** The largest block any stop saw (graph allocation sites, exit blocks); `null` if none was seen. */
  maxBlockBytes: number | null;
  liveBlocksAtExit: number;
  leakedBlocksAtExit: number;
  leakCheck: HeapStats["leak_check"] | null;
}

export function allocatorStats(frames: readonly Pick<ExecutionSnapshot, "heap" | "graph">[], terminal: TerminalEvent | null): AllocatorStats {
  let last: HeapStats | null = null;
  let maxBlock: number | null = null;
  const seen = (size: number) => {
    if (size > 0 && (maxBlock === null || size > maxBlock)) maxBlock = size;
  };
  for (const frame of frames) {
    if (frame.heap) last = frame.heap;
    for (const node of frame.graph.nodes) if (node.allocation) seen(node.allocation.size);
  }
  if (terminal?.event === "completed") for (const block of terminal.heap_exit?.blocks ?? []) seen(block.size);
  const totalAllocs = last?.total_allocs ?? 0;
  const totalBytes = last?.total_allocated_bytes ?? 0;
  return {
    totalAllocs,
    totalFrees: last?.total_frees ?? 0,
    totalBytes,
    avgBlockBytes: totalAllocs > 0 ? totalBytes / totalAllocs : null,
    maxBlockBytes: maxBlock,
    liveBlocksAtExit: last?.live_blocks ?? 0,
    leakedBlocksAtExit: last?.leaked_blocks ?? 0,
    leakCheck: last?.leak_check ?? null,
  };
}

export interface StopCoverage {
  /** Lines inside a function body that hold code (not only braces). */
  candidateLines: number;
  /** Candidate lines at least one recorded stop arrived at. */
  hitLines: number;
  /** `hitLines / candidateLines` in percent; 0 without candidates. */
  percent: number;
  /** Candidate lines no stop reached, merged across lines that hold no code. */
  untouched: LineRange[];
  caveats: string[];
}

export interface CoverageInput {
  code: string;
  file: string;
  frames: readonly LocatedFrame[];
  toBuffer: FileMapper;
  traceMode: TraceMode;
  window: RecordingWindow | null;
  partial: boolean;
}

function candidateLines(code: string): number[] {
  const tokens = lexC(code);
  const codeLines = new Set(tokens.filter((t) => t.text !== "{" && t.text !== "}").map((t) => t.line));
  const lines = new Set<number>();
  for (const block of codeBlocks(tokens)) {
    if (block.kind !== "function") continue;
    for (let line = block.openLine + 1; line < block.closeLine; line++) if (codeLines.has(line)) lines.add(line);
  }
  return [...lines].sort((a, b) => a - b);
}

/** Which code lines of the buffer the recorded stops reached (not branch or statement coverage). */
export function recordedStopCoverage(input: CoverageInput): StopCoverage {
  const stops = new Set(input.frames.filter((f) => input.toBuffer(f.source_file) === input.file).map((f) => f.line));
  const candidates = candidateLines(input.code);
  const untouched: LineRange[] = [];
  let hit = 0;
  let previousUntouched = false;
  for (const line of candidates) {
    if (stops.has(line)) {
      hit += 1;
      previousUntouched = false;
      continue;
    }
    const open = untouched.at(-1);
    if (previousUntouched && open) open.endLine = line;
    else untouched.push({ startLine: line, endLine: line });
    previousUntouched = true;
  }
  const caveats: string[] = [];
  if (input.traceMode === "over") caveats.push("Recorded in step over mode: lines inside called functions are not stops, so they read as untouched.");
  if (input.window) caveats.push("Only the recording window was recorded: lines run before or after it read as untouched.");
  if (input.partial) caveats.push("The trace is partial: lines after its last stop read as untouched.");
  return { candidateLines: candidates.length, hitLines: hit, percent: candidates.length > 0 ? (100 * hit) / candidates.length : 0, untouched, caveats };
}
