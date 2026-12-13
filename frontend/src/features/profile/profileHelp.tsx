/** What each CPU & cache option does, shown in its info tip. */
import type { CacheGeometry } from "../../api/contracts";
import { geometryText } from "./profileModel";

function Code({ children }: { children: React.ReactNode }) {
  return <code className="rounded bg-canvas px-1 font-mono text-[11px] text-slate-200">{children}</code>;
}

/** `geometry` is the last cache the backend reported simulating, if any. */
export function SimulateCacheHelp({ geometry }: { geometry: CacheGeometry | null }) {
  return (
    <>
      <p>
        Valgrind runs your program on a <strong>simulated</strong> cache hierarchy (a first-level instruction cache I1, a first-level data cache D1 and a last-level cache
        LL) with a fixed size and line length, and counts every hit and miss.
      </p>
      <p className="mt-1.5 font-mono text-[11px] text-slate-400">{geometry ? geometryText(geometry) : "The exact geometry is reported with the first simulated profile."}</p>
      <p className="mt-1.5">
        Because the cache is simulated, the counts are deterministic: the same program gives the same misses on every machine, whatever CPU the server has. The cost is
        speed: a cache run is roughly 3–4× slower on memory-heavy programs.
      </p>
    </>
  );
}

export function BindNowHelp() {
  return (
    <>
      <p>
        Calls into shared libraries (<Code>malloc</Code>, <Code>printf</Code>, <Code>free</Code>) go through the PLT. By default the dynamic loader resolves each symbol the
        first time it is called (lazy binding), so that first call runs <Code>_dl_runtime_resolve</Code>, <Code>_dl_fixup</Code> and symbol lookups with many{" "}
        <Code>strcmp</Code> calls inside <Code>main</Code>.
      </p>
      <p className="mt-1.5">
        On (the default) runs with <Code>LD_BIND_NOW=1</Code>: every symbol is resolved before <Code>main</Code>, so a small program&apos;s profile shows its own work, not
        the loader&apos;s. Turn it off to study how PLT/GOT lazy binding works.
      </p>
    </>
  );
}

export function ScopeHelp() {
  return (
    <p>
      <strong>Your code</strong> lists only the functions you wrote. <strong>All</strong> adds library code (<Code>malloc</Code>, <Code>printf</Code> and what they call),
      to see how much an allocator or formatted output costs. The start-up frames that only call <Code>main</Code> stay at the bottom, dimmed.
    </p>
  );
}

export function MinShareHelp() {
  return (
    <p>
      Hides functions and lines below this share of the active metric&apos;s total, so the few rows that matter stand out. A function or line stays if its own cost or the
      cost of what it calls reaches the threshold. Set it to 0% to show everything.
    </p>
  );
}

export function MetricHelp() {
  return (
    <>
      <ul className="list-disc space-y-1 pl-4">
        <li>
          <strong>Instructions (Ir)</strong>: machine instructions executed. Exact and repeatable.
        </li>
        <li>
          <strong>Data accesses (Dr+Dw)</strong>: memory reads and writes made by those instructions.
        </li>
        <li>
          <strong>L1 misses</strong>: accesses not found in the simulated first-level caches, which then go to the last-level cache.
        </li>
        <li>
          <strong>LL misses</strong>: accesses not found in the last-level cache either, so they go to main memory (the slowest).
        </li>
      </ul>
      <p className="mt-1.5">
        The last three need <strong>Simulate cache</strong>. The metric sets the bars and the order of both tables, and the editor&apos;s <strong>CPU</strong> heat.
      </p>
    </>
  );
}
