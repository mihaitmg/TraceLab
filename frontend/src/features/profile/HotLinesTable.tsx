/** "Hot lines": the user lines that executed the most instructions; each jumps to the editor. */
import type { ProfileResponse } from "../../api/contracts";
import { editorStore } from "../../session/editorStore";
import { formatCount } from "../audit/auditModel";
import { ShareCell, SortHeader } from "./costCells";
import { hotLineRows, l1Misses, llMisses } from "./profileModel";
import { useSort } from "./useSort";

const LIMIT = 50;

export function HotLinesTable({ result }: { result: ProfileResponse }) {
  const [sort, onSort] = useSort({ key: "self", dir: "desc" });
  const rows = hotLineRows(result, sort.key, sort.dir, LIMIT);
  if (rows.length === 0) return null;
  const cache = result.cache !== null;
  // Calls and inclusive costs are hidden where Callgrind cannot tell calls from branches.
  const callGraph = result.call_graph_reliable;
  return (
    <section className="overflow-x-auto rounded-lg border border-line bg-panel">
      <table aria-label="Hot lines" className="w-full border-collapse font-mono text-[11px]">
        <caption className="px-3 py-2 text-left text-xs font-semibold text-slate-300">
          Hot lines
          {result.lines.length > LIMIT && <span className="ml-2 font-normal text-slate-500">top {LIMIT} of {result.lines.length}</span>}
        </caption>
        <thead>
          <tr className="border-y border-line text-[10px] text-slate-400">
            <th scope="col" className="px-3 py-1.5 text-left font-semibold uppercase tracking-wider">
              Line
            </th>
            <SortHeader label="Function" column="name" sort={sort} onSort={onSort} />
            {callGraph && <SortHeader label="Calls" column="calls" sort={sort} onSort={onSort} title="Calls made from this line" />}
            <SortHeader label="Self" column="self" sort={sort} onSort={onSort} title="Instructions executed on this line" />
            {callGraph && <SortHeader label="Inclusive" column="inclusive" sort={sort} onSort={onSort} title="This line plus the functions it called (recursive calls counted once)" />}
            {cache && <SortHeader label="Simulated L1 misses" column="l1Misses" sort={sort} onSort={onSort} />}
            {cache && <SortHeader label="Simulated LL misses" column="llMisses" sort={sort} onSort={onSort} />}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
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
              <td className="px-3 py-1 text-emerald-300">{row.name}</td>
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
