/**
 * CPU & cache tab: runs the program once under Valgrind Callgrind (`POST /api/profile`)
 * and shows exact instruction counts (`Ir`) per function and per line, with an optional
 * simulated cache of a fixed geometry. A run stopped by the timeout still shows the costs
 * counted so far, marked partial.
 */
import { AlertTriangle, Gauge, Info, Loader2, Play, Square, Terminal, TimerOff } from "lucide-react";
import type { ProfileResponse } from "../../api/contracts";
import { EmptyState } from "../../components/EmptyState";
import { IconButton } from "../../components/IconButton";
import { InfoTip } from "../../components/InfoTip";
import { OutputDrawer } from "../../components/OutputDrawer";
import { isStale } from "../../session/onDemandStore";
import { profileStore, useProfile } from "../../session/profileStore";
import { profileViewStore, useProfileView } from "../../session/profileViewStore";
import { useWorkspace } from "../../session/workspaceStore";
import { CacheGeometryNote } from "./CacheGeometryNote";
import { FunctionsTable } from "./FunctionsTable";
import { HotLinesTable } from "./HotLinesTable";
import { ProfileControls } from "./ProfileControls";
import { BindNowHelp, SimulateCacheHelp } from "./profileHelp";
import { CALL_GRAPH_UNRELIABLE, isPartial } from "./profileModel";
import { ProfileSummary } from "./ProfileSummary";

function RunOption({ label, checked, disabled, onChange, help }: { label: string; checked: boolean; disabled: boolean; onChange: (value: boolean) => void; help: React.ReactNode }) {
  return (
    <span className="flex items-center gap-1">
      <label className="flex cursor-pointer items-center gap-1.5 font-mono text-[11px] text-slate-300">
        <input
          type="checkbox"
          checked={checked}
          disabled={disabled}
          onChange={(event) => {
            onChange(event.target.checked);
          }}
          className="accent-emerald-500"
        />
        {label}
      </label>
      <InfoTip label={`About ${label}`}>{help}</InfoTip>
    </span>
  );
}

function Chip({ tone, title, children }: { tone: "amber" | "sky"; title: string; children: React.ReactNode }) {
  const styles = tone === "amber" ? "border-amber-500/50 bg-amber-950/50 text-amber-200" : "border-sky-500/50 bg-sky-950/50 text-sky-200";
  return (
    <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${styles}`} title={title}>
      {children}
    </span>
  );
}

export function ProfilePanel() {
  const status = useProfile((s) => s.status);
  const result = useProfile((s) => s.result);
  const failure = useProfile((s) => s.failure);
  const durationMs = useProfile((s) => s.durationMs);
  const source = useProfile((s) => s.source);
  const code = useWorkspace((s) => s.code);
  const stdin = useWorkspace((s) => s.stdin);
  const simulateCache = useProfileView((s) => s.simulateCache);
  const bindNow = useProfileView((s) => s.bindNow);
  const stale = isStale({ source }, code, stdin);
  // The run options describe the next run; say so when the report shown ran with others.
  const optionsChanged = source !== null && (source.simulateCache !== simulateCache || source.bindNow !== bindNow);
  const running = status === "running";

  const run = () => {
    profileStore.getState().run(code, stdin, simulateCache, bindNow);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 flex-col gap-1 border-b border-line bg-panel/60 px-3 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-auto flex min-w-0 items-center gap-2">
            <Gauge className="size-4 shrink-0 text-emerald-400" />
            <h2 className="truncate font-mono text-xs font-bold text-slate-200">Valgrind Callgrind</h2>
            {result && !running && durationMs !== null && <span className="hidden font-mono text-[11px] text-slate-500 sm:inline">{(durationMs / 1000).toFixed(1)} s</span>}
            {result && isPartial(result) && (
              <Chip tone="amber" title="Callgrind did not see the whole run: the costs stop at the cut-off">
                partial profile
              </Chip>
            )}
            {stale && result && (
              <Chip tone="amber" title="The source or stdin changed since this profile was produced">
                outdated: source changed
              </Chip>
            )}
            {optionsChanged && result && !running && (
              <Chip tone="sky" title="Simulate cache or Resolve symbols before main differs from the run shown: Re-run profile to apply it">
                options changed
              </Chip>
            )}
          </div>
          <RunOption label="Simulate cache" checked={simulateCache} disabled={running} onChange={profileViewStore.getState().setSimulateCache} help={<SimulateCacheHelp geometry={result?.cache ?? null} />} />
          <RunOption label="Resolve symbols before main" checked={bindNow} disabled={running} onChange={profileViewStore.getState().setBindNow} help={<BindNowHelp />} />
          {running ? (
            <IconButton tone="danger" showLabel label="Cancel profile" icon={<Square className="size-3.5" />} onClick={profileStore.getState().cancel} />
          ) : (
            <IconButton tone="primary" showLabel label={result ? "Re-run profile" : "Run profile"} icon={<Play className="size-3.5" />} onClick={run} disabled={code.trim() === ""} />
          )}
        </div>
        {(simulateCache || result?.cache) && <CacheGeometryNote geometry={result?.cache ?? null} />}
      </div>

      <div className="relative min-h-0 flex-1 overflow-y-auto">
        {running && (
          <div role="status" className="flex items-center gap-2 border-b border-sky-500/30 bg-sky-950/40 px-4 py-2 text-xs text-sky-200">
            <Loader2 className="size-3.5 animate-spin" /> Running the program under Valgrind Callgrind{simulateCache ? " with a simulated cache" : ""}…
          </div>
        )}
        {failure && (
          <div role="alert" className="flex items-start gap-2 border-b border-rose-500/40 bg-rose-950/50 px-4 py-2.5 text-xs text-rose-200">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
            <div>
              <p className="font-semibold">{failure.title}</p>
              <p className="text-rose-300/90">{failure.detail}</p>
            </div>
          </div>
        )}
        {result ? (
          <ProfileReport result={result} />
        ) : (
          !running && (
            <EmptyState icon={<Gauge className="size-10" strokeWidth={1.5} />} title="No CPU profile yet">
              Run the program once under Valgrind Callgrind to count exactly how many instructions each function and line executes. Turn on the simulated cache
              to compare cache-friendly and cache-unfriendly code; the numbers come from a fixed simulated cache, not your CPU.
            </EmptyState>
          )
        )}
      </div>
    </div>
  );
}

function ProfileReport({ result }: { result: ProfileResponse }) {
  const hasCosts = result.status === "completed" || result.status === "timeout";
  return (
    <div className="flex flex-col gap-4 p-4">
      {isPartial(result) && (
        <section aria-label="Partial profile" className="flex items-start gap-3 rounded-xl border border-amber-500/60 bg-amber-950/40 p-3 text-amber-100">
          <TimerOff className="mt-0.5 size-5 shrink-0 text-amber-400" />
          <div className="min-w-0 text-xs">
            <p className="font-mono text-sm font-extrabold">Partial profile</p>
            <p className="opacity-85">{result.detail ?? "The profile was cut off; only the costs read are shown."}</p>
          </div>
        </section>
      )}
      {result.status === "compile_error" && result.compile_error && (
        <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg border border-rose-500/40 bg-canvas p-3 font-mono text-xs text-rose-200">{result.compile_error}</pre>
      )}
      {result.status === "error" && (
        <div role="alert" className="rounded-lg border border-rose-500/40 bg-rose-950/50 p-3 text-xs text-rose-200">
          {result.detail ?? "The profile failed."}
        </div>
      )}
      {hasCosts && result.signal && (
        <p className="font-mono text-[11px] text-amber-300">The program was stopped by {result.signal}; costs up to that point are shown.</p>
      )}
      {hasCosts && !result.call_graph_reliable && (
        <section aria-label="Call graph unavailable" className="flex items-start gap-3 rounded-xl border border-sky-500/40 bg-sky-950/30 p-3 text-sky-100">
          <Info className="mt-0.5 size-5 shrink-0 text-sky-400" />
          <div className="min-w-0 text-xs">
            <p className="font-mono text-sm font-extrabold">Self costs only on this CPU</p>
            <p className="opacity-85">{CALL_GRAPH_UNRELIABLE}</p>
          </div>
        </section>
      )}
      {hasCosts && <ProfileSummary result={result} />}
      {hasCosts && result.functions.length > 0 && <ProfileControls result={result} />}
      {hasCosts && <FunctionsTable result={result} />}
      {hasCosts && <HotLinesTable result={result} />}
      <OutputDrawer title="Program output (stdout)" text={result.stdout} />
      {result.stderr.trim() !== "" && <OutputDrawer title="Program errors (stderr)" text={result.stderr} />}
      <OutputDrawer title="Raw Callgrind summary" text={result.log} icon={<Terminal className="size-3.5 text-emerald-400" />} />
    </div>
  );
}
