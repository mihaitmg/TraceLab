/**
 * Execution coverage of the recording, for the editor: a scrub-synced per-line heat (stops
 * up to the cursor, levelled against the whole recording) and the blocks that have no
 * recorded stop at all. Both are keyed by buffer through a `FileMapper`.
 */
import type { LocatedFrame } from "../../session/navigation";
import type { FileMapper } from "../../session/sourceFiles";
import { type CodeBlock, type LineRange, unreachedRanges } from "./codeBlocks";

export const HEAT_LEVELS = 5;

export interface LineHeat {
  line: number;
  /** Stops on this line from the first recorded stop up to the cursor. */
  soFar: number;
  /** Stops on this line in the whole recording. */
  total: number;
  /** 1 … HEAT_LEVELS, logarithmic in `soFar` against the hottest line of the recording. */
  level: number;
}

export function lineHeat(frames: readonly LocatedFrame[], cursor: number, file: string, toBuffer: FileMapper): LineHeat[] {
  const total = new Map<number, number>();
  const soFar = new Map<number, number>();
  const last = Math.min(cursor, frames.length - 1);
  frames.forEach((frame, i) => {
    if (toBuffer(frame.source_file) !== file) return;
    total.set(frame.line, (total.get(frame.line) ?? 0) + 1);
    if (i <= last) soFar.set(frame.line, (soFar.get(frame.line) ?? 0) + 1);
  });
  const hottest = Math.log1p(Math.max(0, ...total.values()));
  return [...soFar.entries()]
    .sort(([a], [b]) => a - b)
    .map(([line, count]) => ({
      line,
      soFar: count,
      total: total.get(line) ?? count,
      level: Math.max(1, Math.min(HEAT_LEVELS, Math.ceil((HEAT_LEVELS * Math.log1p(count)) / hottest))),
    }));
}

export function heatTooltip(heat: LineHeat): string {
  return `Line ${heat.line} · ${heat.soFar} ${heat.soFar === 1 ? "stop" : "stops"} so far · ${heat.total} in the recording`;
}

/**
 * Blocks with no recorded stop, only for a finished recording of exactly the source on
 * screen: while recording, or after an edit, "no stop yet" would read as "never runs".
 */
export function unreachedFor(input: {
  live: boolean;
  frames: readonly LocatedFrame[];
  recordedCode: string | null;
  code: string;
  file: string;
  toBuffer: FileMapper;
  blocks: readonly CodeBlock[];
}): LineRange[] {
  const { live, frames, recordedCode, code, file, toBuffer, blocks } = input;
  if (live || frames.length === 0 || recordedCode !== code) return [];
  const stopLines = new Set(frames.filter((frame) => toBuffer(frame.source_file) === file).map((frame) => frame.line));
  return unreachedRanges(blocks, stopLines);
}
