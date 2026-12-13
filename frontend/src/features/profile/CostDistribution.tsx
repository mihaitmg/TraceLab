/**
 * Distribution bars of the profile summary, in plain CSS: where the active metric went
 * (top user functions, the rest of the user code, library code) and, for a cache run,
 * the simulated reference mix and hit/miss proportions.
 */
import type { ProfileCosts } from "../../api/contracts";
import { cn } from "../../lib/cn";
import { editorStore } from "../../session/editorStore";
import { formatCount } from "../audit/auditModel";
import { type AccessMix, type BreakdownSegment, type Metric, metricInfo, type MixPart } from "./profileMetrics";
import { formatPercent } from "./profileModel";

/** Categorical slots for the top functions (validated for CVD separation on the dark panel). */
const BLUE = "#338ced";
const ORANGE = "#e76624";
const AQUA = "#00a888";
const YELLOW = "#d28e05";
const SERIES = [BLUE, ORANGE, AQUA, YELLOW, "#e24d8b"];
const OTHER_USER = "#64748b";
const LIBRARY = "#334155";

function segmentColor(segment: BreakdownSegment, index: number): string {
  if (segment.kind === "other") return OTHER_USER;
  if (segment.kind === "library") return LIBRARY;
  return SERIES[index % SERIES.length] ?? OTHER_USER;
}

function Swatch({ color }: { color: string }) {
  return <span aria-hidden className="inline-block size-2 shrink-0 rounded-sm" style={{ backgroundColor: color }} />;
}

function jump(line: number) {
  editorStore.getState().revealLine(line, "info");
}

export function CostBreakdown({ segments, metric }: { segments: BreakdownSegment[]; metric: Metric }) {
  if (segments.length === 0) return null;
  const info = metricInfo(metric);
  const simulated = info.needsCache ? "Simulated " : "";
  const describe = (segment: BreakdownSegment) => `${segment.label}: ${formatCount(segment.value)} ${info.unit} · ${formatPercent(segment.percent)} of all`;
  return (
    <section aria-label="Cost breakdown" className="rounded-lg border border-line bg-panel p-3">
      <h3 className="mb-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
        Where the {simulated.toLowerCase()}
        {info.unit} went
      </h3>
      <div className="flex h-3 w-full gap-[2px] overflow-hidden rounded">
        {segments.map((segment, index) => {
          const style = { width: `${String(segment.percent)}%`, backgroundColor: segmentColor(segment, index) };
          const className = "h-full min-w-[3px] first:rounded-l last:rounded-r";
          const line = segment.line;
          return line !== null ? (
            <button
              key={segment.key}
              type="button"
              aria-label={`${describe(segment)}. Show line ${String(line)} in the editor`}
              title={`${describe(segment)} · click to show it in the editor`}
              onClick={() => {
                jump(line);
              }}
              className={cn(className, "cursor-pointer transition-opacity hover:opacity-80")}
              style={style}
            />
          ) : (
            <div key={segment.key} role="img" aria-label={describe(segment)} title={describe(segment)} className={className} style={style} />
          );
        })}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-slate-300">
        {segments.map((segment, index) => {
          const line = segment.line;
          return (
            <li key={segment.key} className="flex min-w-0 items-center gap-1.5">
              <Swatch color={segmentColor(segment, index)} />
              {line !== null ? (
                <button
                  type="button"
                  onClick={() => {
                    jump(line);
                  }}
                  className="cursor-pointer truncate text-slate-200 underline decoration-dotted underline-offset-2 hover:text-emerald-200"
                  title={`Show ${segment.label} (line ${String(line)}) in the editor`}
                >
                  {segment.label}
                </button>
              ) : (
                <span className="truncate text-slate-400">{segment.label}</span>
              )}
              <span className="text-slate-500">{formatPercent(segment.percent)}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

const MIX_COLORS: Record<MixPart["key"], string> = { ir: BLUE, dr: AQUA, dw: YELLOW, hit: "#475569", miss: ORANGE };

function MixBar({ label, detail, parts }: { label: string; detail: string; parts: MixPart[] }) {
  const shown = parts.filter((part) => part.value > 0);
  return (
    <div className="grid grid-cols-[7rem_1fr] items-center gap-x-3 gap-y-1">
      <div className="font-mono text-[11px] text-slate-300" title={detail}>
        {label}
      </div>
      <div className="flex h-2.5 w-full gap-[2px] overflow-hidden rounded bg-canvas">
        {shown.map((part) => (
          <div
            key={part.key}
            role="img"
            aria-label={`${part.label}: ${formatCount(part.value)} · ${formatPercent(part.percent)}`}
            title={`Simulated ${part.label}: ${formatCount(part.value)} · ${formatPercent(part.percent)}`}
            className="h-full min-w-[3px] first:rounded-l last:rounded-r"
            style={{ width: `${String(part.percent)}%`, backgroundColor: MIX_COLORS[part.key] }}
          />
        ))}
      </div>
      <div />
      <div className="flex flex-wrap gap-x-3 font-mono text-[10px] text-slate-400">
        {parts.map((part) => (
          <span key={part.key} className="flex items-center gap-1">
            <Swatch color={MIX_COLORS[part.key]} />
            {part.label} {formatPercent(part.percent)}
          </span>
        ))}
      </div>
    </div>
  );
}

export function AccessDistribution({ mix, totals }: { mix: AccessMix; totals: ProfileCosts }) {
  return (
    <section aria-label="Simulated access distribution" className="flex flex-col gap-2 rounded-lg border border-line bg-panel p-3">
      <h3 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">
        Simulated memory references <span className="font-normal normal-case tracking-normal text-slate-500">({formatCount(totals.ir + totals.dr + totals.dw)} in all)</span>
      </h3>
      <MixBar label="Reference mix" detail="Instruction fetches, data reads and data writes" parts={mix.references} />
      <MixBar label="L1" detail="Every reference first tries the first-level caches (I1 for instructions, D1 for data)" parts={mix.l1} />
      <MixBar label="LL (L1 misses)" detail="The references that missed L1 go to the last-level cache; its misses go to main memory" parts={mix.ll} />
    </section>
  );
}
