/** Table pieces shared by the Functions and Hot lines tables: sortable headers and share bars. */
import { ArrowDown, ArrowUp } from "lucide-react";
import { cn } from "../../lib/cn";
import { formatCount } from "../audit/auditModel";
import { type Metric, metricInfo } from "./profileMetrics";
import { formatMetric, formatPercent, type SortKey } from "./profileModel";
import type { SortState } from "./useSort";

export function SortHeader({ label, column, sort, onSort, title }: { label: string; column: SortKey; sort: SortState; onSort: (key: SortKey) => void; title?: string }) {
  const active = sort.key === column;
  const Arrow = sort.dir === "asc" ? ArrowUp : ArrowDown;
  return (
    <th scope="col" aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"} className="px-3 py-1.5 text-left font-semibold">
      <button
        type="button"
        title={title}
        onClick={() => {
          onSort(column);
        }}
        className={cn("inline-flex cursor-pointer items-center gap-1 uppercase tracking-wider hover:text-slate-200", active && "text-emerald-300")}
      >
        {label}
        {active && <Arrow className="size-3" />}
      </button>
    </th>
  );
}

/** A count of the active metric with a bar of its share of the program total. */
export function ShareCell({ value, percent, metric }: { value: number; percent: number; metric: Metric }) {
  const simulated = metricInfo(metric).needsCache ? "simulated " : "";
  return (
    <td className="px-3 py-1">
      <div className="flex min-w-36 items-center gap-2" title={`${simulated}${formatMetric(value, metric)} · ${formatPercent(percent)} of all ${metricInfo(metric).unit}`}>
        <div className="h-1.5 w-16 shrink-0 overflow-hidden rounded-full border border-line bg-canvas">
          <div className="h-full bg-emerald-400" style={{ width: `${String(percent)}%` }} />
        </div>
        <span className="w-12 shrink-0 text-right text-slate-200">{formatPercent(percent)}</span>
        <span className="text-slate-500">{formatCount(value)}</span>
      </div>
    </td>
  );
}

/** A muted dash for a figure that says nothing (no calls, nothing beyond self). */
export function Dash({ title }: { title: string }) {
  return (
    <span className="text-slate-600" title={title}>
      —
    </span>
  );
}

/** "showing X of Y" with a one-click reset, while the minimum share hides rows. */
export function HiddenRows({ shown, total, onShowAll }: { shown: number; total: number; onShowAll: () => void }) {
  if (shown >= total) return null;
  return (
    <span className="ml-2 font-normal text-slate-500">
      showing {shown} of {total}
      <button type="button" onClick={onShowAll} className="ml-2 cursor-pointer text-sky-300 underline decoration-dotted underline-offset-2 hover:text-sky-200">
        Show all
      </button>
    </span>
  );
}
