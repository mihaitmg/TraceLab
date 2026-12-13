/**
 * Summary of a profile: instructions executed, the hot function and, with a simulated
 * cache, miss rates; then where the active metric went and the simulated access mix.
 */
import type { ProfileResponse } from "../../api/contracts";
import { editorStore } from "../../session/editorStore";
import { useProfileView } from "../../session/profileViewStore";
import { formatCount } from "../audit/auditModel";
import { AccessDistribution, CostBreakdown } from "./CostDistribution";
import { accessMix, costBreakdown, effectiveMetric } from "./profileMetrics";
import { firstLines, formatPercent, summarize } from "./profileModel";

function Card({ label, value, detail, title }: { label: string; value: React.ReactNode; detail: string; title?: string }) {
  return (
    <div className="rounded-lg border border-line bg-panel p-3" title={title}>
      <div className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">{label}</div>
      <div className="mt-1 truncate font-mono text-lg font-extrabold text-slate-100">{value}</div>
      <div className="font-mono text-[11px] text-slate-500">{detail}</div>
    </div>
  );
}

export function ProfileSummary({ result }: { result: ProfileResponse }) {
  const metric = effectiveMetric(
    useProfileView((s) => s.metric),
    result,
  );
  const summary = summarize(result);
  const lines = firstLines(result);
  const hotLine = summary.hot ? (lines.get(summary.hot.name) ?? null) : null;
  return (
    <div className="flex flex-col gap-3">
      <section aria-label="Profile summary" className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Card
          label="Instructions (Ir)"
          value={formatCount(summary.totalIr)}
          detail={`${formatPercent(summary.userPercent)} in your code${summary.partial ? " · partial" : ""}`}
          title="Instructions Callgrind counted while main ran (exact and repeatable)"
        />
        <Card
          label="Hot function"
          value={
            summary.hot && hotLine !== null ? (
              <button
                type="button"
                onClick={() => {
                  editorStore.getState().revealLine(hotLine, "info");
                }}
                className="cursor-pointer text-emerald-300 underline decoration-dotted underline-offset-4 hover:text-emerald-200"
                title={`Show line ${String(hotLine)} in the editor`}
              >
                {summary.hot.name}
              </button>
            ) : (
              (summary.hot?.name ?? "—")
            )
          }
          detail={summary.hot ? `${formatPercent(summary.hot.percent)} of all instructions, in its own lines` : "no instructions in your functions"}
        />
        {summary.cache && (
          <>
            <Card label="Simulated L1 miss rate" value={formatPercent(100 * summary.cache.l1)} detail="L1 misses per instruction fetch and data access" />
            <Card label="Simulated LL miss rate" value={formatPercent(100 * summary.cache.ll)} detail="last-level misses (main-memory accesses)" />
          </>
        )}
      </section>
      <CostBreakdown segments={costBreakdown(result, metric, lines)} metric={metric} />
      {result.cache && <AccessDistribution mix={accessMix(result.totals)} totals={result.totals} />}
    </div>
  );
}
