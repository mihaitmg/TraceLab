/** Table pieces shared by the Functions and Hot lines tables: sortable headers and share bars. */
import { ArrowDown, ArrowUp } from "lucide-react";
import { cn } from "../../lib/cn";
import { formatPercent, formatIr, type SortKey } from "./profileModel";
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

/** An `Ir` count with a bar of its share of the program total. */
export function ShareCell({ ir, percent }: { ir: number; percent: number }) {
  return (
    <td className="px-3 py-1">
      <div className="flex min-w-36 items-center gap-2" title={`${formatIr(ir)} · ${formatPercent(percent)} of all instructions`}>
        <div className="h-1.5 w-16 shrink-0 overflow-hidden rounded-full border border-line bg-canvas">
          <div className="h-full bg-emerald-400" style={{ width: `${String(percent)}%` }} />
        </div>
        <span className="w-12 shrink-0 text-right text-slate-200">{formatPercent(percent)}</span>
        <span className="text-slate-500">{formatIr(ir).replace(" Ir", "")}</span>
      </div>
    </td>
  );
}
