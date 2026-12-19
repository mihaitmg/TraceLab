/**
 * "Functions": self and inclusive cost per function in the active metric, sortable and
 * filtered by scope and minimum share; user functions jump to their code.
 */
import type { ProfileResponse } from "../../api/contracts";
import { cn } from "../../lib/cn";
import { editorStore } from "../../session/editorStore";
import { profileViewStore, useProfileView } from "../../session/profileViewStore";
import { formatCount } from "../audit/auditModel";
import { Dash, HiddenRows, ShareCell, SortHeader } from "./costCells";
import { effectiveMetric, meetsShare, metricInfo } from "./profileMetrics";
import { formatPerCall, functionRows, irPerCall, l1Misses, llMisses, missColumns } from "./profileModel";
import { fallbackSort, useSort } from "./useSort";

const STARTUP_TITLE = "Start-up frame: it runs nothing of its own while main is counted and only calls main, so it always shows 0% self and 100% inclusive";

export function FunctionsTable({ result }: { result: ProfileResponse }) {
  const [chosen, onSort] = useSort({ key: "self", dir: "desc" });
  const scope = useProfileView((s) => s.scope);
  const minShare = useProfileView((s) => s.minShare);
  const metric = effectiveMetric(
    useProfileView((s) => s.metric),
    result,
  );
  // Calls and inclusive costs are hidden where Callgrind cannot tell calls from branches.
  const callGraph = result.call_graph_reliable;
  const misses = missColumns(result.cache !== null, metric);
  const sort = fallbackSort(chosen, { ...misses, callGraph });
  const scoped = functionRows(result, { sort: sort.key, dir: sort.dir, metric }).filter((row) => scope === "all" || row.isUser);
  const rows = scoped.filter((row) => row.isStartup || meetsShare(row, minShare, callGraph));
  if (scoped.length === 0) return null;
  const unit = metricInfo(metric).unit;
  return (
    <section className="overflow-x-auto rounded-lg border border-line bg-panel">
      <table aria-label="Functions" className="w-full border-collapse font-mono text-[11px]">
        <caption className="px-3 py-2 text-left text-xs font-semibold text-slate-300">
          Functions
          <HiddenRows
            shown={rows.length}
            total={scoped.length}
            onShowAll={() => {
              profileViewStore.getState().setMinShare(0);
            }}
          />
          {scope === "all" && result.functions_dropped > 0 && <span className="ml-2 font-normal text-slate-500">+{result.functions_dropped} smaller library functions not shown</span>}
        </caption>
        <thead>
          <tr className="border-y border-line text-[10px] text-slate-400">
            <SortHeader label="Function" column="name" sort={sort} onSort={onSort} />
            {callGraph && <SortHeader label="Calls" column="calls" sort={sort} onSort={onSort} />}
            {callGraph && (
              <SortHeader
                label="Ir / call"
                column="perCall"
                sort={sort}
                onSort={onSort}
                title="Average instructions per call: the function's own Ir (self, not what it calls) divided by its number of calls"
              />
            )}
            <SortHeader label="Self" column="self" sort={sort} onSort={onSort} title={`${unit} in the function's own lines`} />
            {callGraph && <SortHeader label="Inclusive" column="inclusive" sort={sort} onSort={onSort} title={`Own ${unit} plus everything it called (recursion counted once)`} />}
            {misses.l1 && <SortHeader label="Simulated L1 misses" column="l1Misses" sort={sort} onSort={onSort} />}
            {misses.ll && <SortHeader label="Simulated LL misses" column="llMisses" sort={sort} onSort={onSort} />}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const perCall = irPerCall(row.self.ir, row.calls);
            return (
              <tr
                key={row.key}
                data-startup={row.isStartup || undefined}
                className={cn("border-b border-line/60 last:border-b-0", row.isUser ? "text-slate-200" : "text-slate-500", row.isStartup && "italic opacity-60")}
              >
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
                    <span title={row.isStartup ? STARTUP_TITLE : row.isUser ? undefined : "Library code"}>{row.name}</span>
                  )}
                  {row.isStartup && <span className="ml-2 rounded border border-line px-1 text-[9px] not-italic uppercase tracking-wider text-slate-500">start-up</span>}
                </td>
                {callGraph && <td className="px-3 py-1">{row.calls === 0 ? <Dash title="Not called while main was counted" /> : formatCount(row.calls)}</td>}
                {callGraph && <td className="px-3 py-1 text-slate-300">{perCall === null ? <Dash title="Not called while main was counted" /> : formatPerCall(perCall)}</td>}
                <ShareCell value={row.selfValue} percent={row.selfPercent} metric={metric} />
                {callGraph && <ShareCell value={row.inclusiveValue} percent={row.inclusivePercent} metric={metric} />}
                {misses.l1 && <td className="px-3 py-1">{formatCount(l1Misses(row.self))}</td>}
                {misses.ll && <td className="px-3 py-1">{formatCount(llMisses(row.self))}</td>}
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
