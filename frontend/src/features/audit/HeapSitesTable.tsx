/** "Allocation sites": the heap cost Memcheck charged to each user line, most bytes first. */
import type { HeapSiteCost } from "../../api/contracts";
import { editorStore } from "../../session/editorStore";
import { heapSiteRows } from "./auditModel";

const COLUMNS = ["Line", "Function", "Allocs", "Allocated", "Freed", "In use at exit", "Via"] as const;

export function HeapSitesTable({ sites }: { sites: readonly HeapSiteCost[] }) {
  if (sites.length === 0) return null;
  return (
    <section className="overflow-x-auto rounded-lg border border-line bg-panel">
      <table aria-label="Allocation sites" className="w-full border-collapse font-mono text-[11px]">
        <caption className="px-3 py-2 text-left text-xs font-semibold text-slate-300">Allocation sites</caption>
        <thead>
          <tr className="border-y border-line text-[10px] uppercase tracking-wider text-slate-400">
            {COLUMNS.map((column) => (
              <th key={column} scope="col" className="px-3 py-1.5 text-left font-semibold">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {heapSiteRows(sites).map((row) => (
            <tr key={row.key} className="border-b border-line/60 text-slate-300 last:border-b-0">
              <td className="px-3 py-1">
                <button
                  type="button"
                  onClick={() => {
                    editorStore.getState().revealLine(row.line, "warning");
                  }}
                  className="cursor-pointer text-sky-300 underline decoration-dotted underline-offset-2 hover:text-sky-200"
                  title={`Show line ${String(row.line)} in the editor`}
                >
                  {row.line}
                </button>
              </td>
              <td className="px-3 py-1 text-emerald-300">{row.fn}</td>
              <td className="px-3 py-1">{row.allocs}</td>
              <td className="px-3 py-1">{row.allocated}</td>
              <td className="px-3 py-1">{row.freed}</td>
              <td className="px-3 py-1">{row.inUseAtExit}</td>
              <td className="px-3 py-1 text-slate-400">{row.callees}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
