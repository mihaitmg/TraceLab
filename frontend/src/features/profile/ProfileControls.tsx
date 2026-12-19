/** The report's filter and metric bar: scope, minimum share and the active metric. */
import type { ProfileResponse } from "../../api/contracts";
import { InfoTip } from "../../components/InfoTip";
import { onRovingKeyDown, rovingTabIndex } from "../../components/rovingFocus";
import { cn } from "../../lib/cn";
import { useProfileView, profileViewStore } from "../../session/profileViewStore";
import { MetricHelp, MinShareHelp, ScopeHelp } from "./profileHelp";
import { effectiveMetric, METRICS, MIN_SHARE_MAX, MIN_SHARE_STEP, scopeCounts } from "./profileMetrics";

interface Choice<T extends string> {
  value: T;
  label: string;
  disabled?: boolean;
  title?: string | undefined;
}

function Segmented<T extends string>({ label, value, choices, onChange }: { label: string; value: T; choices: Choice<T>[]; onChange: (value: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} onKeyDown={onRovingKeyDown} className="inline-flex flex-wrap overflow-hidden rounded-md border border-line">
      {choices.map((choice) => (
        <button
          key={choice.value}
          type="button"
          role="radio"
          aria-checked={choice.value === value}
          tabIndex={rovingTabIndex(choice.value === value)}
          disabled={choice.disabled}
          title={choice.title}
          onClick={() => {
            onChange(choice.value);
          }}
          className={cn(
            "cursor-pointer whitespace-nowrap border-r border-line px-2 py-1 font-mono text-[11px] last:border-r-0",
            choice.value === value ? "bg-emerald-500/15 text-emerald-200" : "text-slate-400 hover:bg-panel-raised hover:text-slate-200",
            choice.disabled && "cursor-not-allowed text-slate-600 hover:bg-transparent hover:text-slate-600",
          )}
        >
          {choice.label}
        </button>
      ))}
    </div>
  );
}

function Field({ label, help, children }: { label: string; help: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-400">{label}</span>
      <InfoTip label={`About ${label.toLowerCase()}`}>{help}</InfoTip>
      {children}
    </div>
  );
}

export function ProfileControls({ result }: { result: ProfileResponse }) {
  const scope = useProfileView((s) => s.scope);
  const minShare = useProfileView((s) => s.minShare);
  const metric = effectiveMetric(
    useProfileView((s) => s.metric),
    result,
  );
  const counts = scopeCounts(result);
  const cache = result.cache !== null;
  const { setScope, setMinShare, setMetric } = profileViewStore.getState();
  return (
    <section aria-label="Report filters" className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-lg border border-line bg-panel px-3 py-2">
      <Field label="Scope" help={<ScopeHelp />}>
        <Segmented
          label="Scope"
          value={scope}
          onChange={setScope}
          choices={[
            { value: "user", label: `Your code (${String(counts.user)})` },
            { value: "all", label: `All (+${String(counts.library)} library)` },
          ]}
        />
      </Field>
      <Field label="Min share" help={<MinShareHelp />}>
        <input
          type="range"
          aria-label="Minimum share"
          min={0}
          max={MIN_SHARE_MAX}
          step={MIN_SHARE_STEP}
          value={minShare}
          onChange={(event) => {
            setMinShare(Number(event.target.value));
          }}
          className="w-24 accent-emerald-500"
        />
        <span className="w-9 font-mono text-[11px] text-slate-300">{`${minShare.toFixed(1)}%`}</span>
      </Field>
      <Field label="Metric" help={<MetricHelp />}>
        <Segmented
          label="Active metric"
          value={metric}
          onChange={setMetric}
          choices={METRICS.map((m) => ({
            value: m.id,
            label: m.label,
            disabled: m.needsCache && !cache,
            title: m.needsCache && !cache ? "Re-run with Simulate cache to count this" : undefined,
          }))}
        />
      </Field>
    </section>
  );
}
