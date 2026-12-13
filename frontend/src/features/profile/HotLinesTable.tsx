/**
 * "Hot lines": the user lines with the highest cost in the active metric, each with its
 * source text (from the profiled snapshot, so numbers and code stay aligned after edits)
 * and a jump to the editor.
 */
import type { ProfileResponse } from "../../api/contracts";
import { editorStore } from "../../session/editorStore";
import { useProfile } from "../../session/profileStore";
import { profileViewStore, useProfileView } from "../../session/profileViewStore";
import { formatCount } from "../audit/auditModel";
import { Dash, HiddenRows, ShareCell, SortHeader } from "./costCells";
import { effectiveMetric, meetsShare, metricInfo } from "./profileMetrics";
import { hotLineRows, l1Misses, llMisses, missColumns } from "./profileModel";
import { fallbackSort, useSort } from "./useSort";

const LIMIT = 50;

export function HotLinesTable({ result }: { result: ProfileResponse }) {
  const [chosen, onSort] = useSort({ key: "self", dir: "desc" });
  const minShare = useProfileView((s) => s.minShare);
  const metric = effectiveMetric(
    useProfileView((s) => s.metric),
    result,
  );
  const source = useProfile((s) => s.source?.code ?? "");
  // Calls and inclusive costs are hidden where Callgrind cannot tell calls from branches.
  const callGraph = result.call_graph_reliable;
  const misses = missColumns(result.cache !== null, metric);
  const sort = fallbackSort(chosen, misses);
  const all = hotLineRows(result, { sort: sort.key, dir: sort.dir, metric });
  const kept = all.filter((row) => meetsShare(row, minShare, callGraph));
  const rows = kept.slice(0, LIMIT);
  if (all.length === 0) return null;
  const unit = metricInfo(metric).unit;
  const sourceLines = source.split("\n");
  return (
    <section className="overflow-x-auto rounded-lg border border-line bg-panel">
      <table aria-label="Hot lines" className="w-full border-collapse font-mono text-[11px]">
        <caption className="px-3 py-2 text-left text-xs font-semibold text-slate-300">
          Hot lines
          {kept.length < all.length ? (
            <HiddenRows
              shown={rows.length}
              total={all.length}
              onShowAll={() => {
                profileViewStore.getState().setMinShare(0);
              }}
            />
          ) : (
            all.length > LIMIT && (
              <span className="ml-2 font-normal text-slate-500">
                top {LIMIT} of {all.length}
              </span>
            )
          )}
        </caption>
        <thead>
          <tr className="border-y border-line text-[10px] text-slate-400">
            <th scope="col" className="px-3 py-1.5 text-left font-semibold uppercase tracking-wider">
              Line
            </th>
            <th scope="col" className="px-3 py-1.5 text-left font-semibold uppercase tracking-wider" title="The line as it was when profiled">
              Code
            </th>
            <SortHeader label="Function" column="name" sort={sort} onSort={onSort} />
            {callGraph && <SortHeader label="Calls" column="calls" sort={sort} onSort={onSort} title="Calls made from this line" />}
            <SortHeader label="Self" column="self" sort={sort} onSort={onSort} title={`${unit} on this line`} />
            {callGraph && <SortHeader label="Inclusive" column="inclusive" sort={sort} onSort={onSort} title={`This line plus the functions it called (recursive calls counted once), in ${unit}`} />}
            {misses.l1 && <SortHeader label="Simulated L1 misses" column="l1Misses" sort={sort} onSort={onSort} />}
            {misses.ll && <SortHeader label="Simulated LL misses" column="llMisses" sort={sort} onSort={onSort} />}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const text = sourceLines[row.line - 1] ?? "";
            return (
              <tr key={row.key} className="border-b border-line/60 text-slate-200 last:border-b-0">
                <td className="px-3 py-1">
                  <button
                    type="button"
                    onClick={() => {
                      editorStore.getState().revealLine(row.line, "info");
                    }}
                    className="cursor-pointer text-sky-300 underline decoration-dotted underline-offset-2 hover:text-sky-200"
                    title={`Show line ${String(row.line)} in the editor`}
                  >
                    {row.line}
                  </button>
                </td>
                <td className="max-w-72 truncate whitespace-pre px-3 py-1 text-slate-400" title={text.trim()} data-testid="hot-line-code">
                  {text.trim()}
                </td>
                <td className="px-3 py-1 text-emerald-300">{row.name}</td>
                {callGraph && <td className="px-3 py-1">{row.calls === 0 ? <Dash title="This line calls no function" /> : formatCount(row.calls)}</td>}
                <ShareCell value={row.selfValue} percent={row.selfPercent} metric={metric} />
                {callGraph &&
                  (row.inclusiveValue === row.selfValue ? (
                    <td className="px-3 py-1">
                      <Dash title={`Same as self: nothing beyond this line's own ${unit} (it calls nothing that adds any, or only itself recursively)`} />
                    </td>
                  ) : (
                    <ShareCell value={row.inclusiveValue} percent={row.inclusivePercent} metric={metric} />
                  ))}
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
