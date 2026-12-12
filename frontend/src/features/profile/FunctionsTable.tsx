/** "Functions": self and inclusive `Ir` per function, sortable; user functions jump to their code. */
import type { ProfileResponse } from "../../api/contracts";
import { cn } from "../../lib/cn";
import { editorStore } from "../../session/editorStore";
import { formatCount } from "../audit/auditModel";
import { ShareCell, SortHeader } from "./costCells";
import { functionRows, l1Misses, llMisses } from "./profileModel";
import { useSort } from "./useSort";

export function FunctionsTable({ result }: { result: ProfileResponse }) {
  const [sort, onSort] = useSort({ key: "self", dir: "desc" });
  const rows = functionRows(result, sort.key, sort.dir);
  if (rows.length === 0) return null;
  const cache = result.cache !== null;
  // Calls and inclusive costs are hidden where Callgrind cannot tell calls from branches.
  const callGraph = result.call_graph_reliable;
  return (
    <section className="overflow-x-auto rounded-lg border border-line bg-panel">
      <table aria-label="Functions" className="w-full border-collapse font-mono text-[11px]">
        <caption className="px-3 py-2 text-left text-xs font-semibold text-slate-300">
          Functions
          {result.functions_dropped > 0 && <span className="ml-2 font-normal text-slate-500">+{result.functions_dropped} smaller library functions not shown</span>}
        </caption>
        <thead>
          <tr className="border-y border-line text-[10px] text-slate-400">
            <SortHeader label="Function" column="name" sort={sort} onSort={onSort} />
            {callGraph && <SortHeader label="Calls" column="calls" sort={sort} onSort={onSort} />}
            <SortHeader label="Self" column="self" sort={sort} onSort={onSort} title="Instructions executed in the function's own lines" />
            {callGraph && <SortHeader label="Inclusive" column="inclusive" sort={sort} onSort={onSort} title="Own instructions plus everything it called (recursion counted once)" />}
            {cache && <SortHeader label="Simulated L1 misses" column="l1Misses" sort={sort} onSort={onSort} />}
            {cache && <SortHeader label="Simulated LL misses" column="llMisses" sort={sort} onSort={onSort} />}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className={cn("border-b border-line/60 last:border-b-0", row.isUser ? "text-slate-200" : "text-slate-500")}>
              <td className="px-3 py-1">
                {row.line !== null ? (
                  <button
                    type="button"
                    onClick={() => {
                      if (row.line !== null) editorStore.getState().revealLine(row.line, "info");
                    }}
                    className="cursor-pointer text-emerald-300 underline decoration-dotted underline-offset-2 hover:text-emerald-200"
                    title={`Show ${row.name} (line ${String(row.line)}) in the editor`}
                  >
                    {row.name}
                  </button>
                ) : (
                  <span title={row.isUser ? undefined : "Library code"}>{row.name}</span>
                )}
              </td>
              {callGraph && <td className="px-3 py-1">{formatCount(row.calls)}</td>}
              <ShareCell ir={row.self.ir} percent={row.selfPercent} />
              {callGraph && <ShareCell ir={row.inclusive.ir} percent={row.inclusivePercent} />}
              {cache && <td className="px-3 py-1">{formatCount(l1Misses(row.self))}</td>}
              {cache && <td className="px-3 py-1">{formatCount(llMisses(row.self))}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
