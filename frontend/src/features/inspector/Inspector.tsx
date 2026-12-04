/**
 * Call stack and the locals of the inspected frame. Locals are already scope-filtered by
 * the backend (declaration line, lexical block, initializer executed), so nothing here
 * guesses which variables are live: it only diffs values against the previous stop.
 *
 * Every frame of the call stack can be picked: a caller shows its locals as it is
 * suspended on its call site (address-taken locals are re-read at every stop, so a
 * `swap(&x, &y)` below it is reflected), and the array view follows the pick.
 */
import { Layers, Variable } from "lucide-react";
import type { ExecutionSnapshot, Scalar } from "../../api/contracts";
import { ValueText } from "../../components/ValueText";
import { cn } from "../../lib/cn";
import { type FrameScope, frameScopes, previousLocals, scopeAt } from "../../session/frames";
import { selectCurrentFrame, selectInspectedDepth, selectPreviousFrame, useTrace } from "../../session/traceStore";

export function Inspector() {
  const frame = useTrace(selectCurrentFrame);
  const previous = useTrace(selectPreviousFrame);
  const depth = useTrace(selectInspectedDepth);
  const selectFrame = useTrace((s) => s.selectFrame);
  const scope = frame && depth !== null ? scopeAt(frame, depth) : null;
  return (
    <aside className="flex h-full min-h-0 flex-col overflow-hidden bg-panel">
      <CallStack frame={frame} inspected={depth} onSelect={selectFrame} />
      <Locals frame={frame} previous={previous} scope={scope} />
    </aside>
  );
}

function PanelHeading({ icon, title, meta }: { icon: React.ReactNode; title: string; meta?: React.ReactNode }) {
  return (
    <h2 className="flex h-8 shrink-0 items-center gap-1.5 border-b border-line/70 px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
      {icon}
      <span>{title}</span>
      {meta !== undefined && <span className="ml-auto flex items-center gap-1.5 font-mono normal-case tracking-normal text-slate-500">{meta}</span>}
    </h2>
  );
}

function CallStack({ frame, inspected, onSelect }: { frame: ExecutionSnapshot | null; inspected: number | null; onSelect: (depth: number | null) => void }) {
  const scopes = frame ? frameScopes(frame) : [];
  return (
    <section className="flex max-h-[40%] shrink-0 flex-col border-b border-line">
      <PanelHeading icon={<Layers className="size-3.5" />} title="Call stack" meta={frame ? `depth ${String(frame.call_stack.length)}` : undefined} />
      <ol className="min-h-0 overflow-y-auto py-1" aria-label="Call stack frames">
        {scopes.length === 0 && <li className="px-3 py-2 text-xs text-slate-600">Not running.</li>}
        {scopes.map((scope) => {
          const selected = scope.depth === inspected;
          const where = scope.line === null ? "" : ` at line ${String(scope.line)}`;
          return (
            <li key={`${String(scope.depth)}-${scope.func}`}>
              <button
                type="button"
                aria-current={selected ? "true" : undefined}
                title={scope.isLeaf ? `Current frame ${scope.func}()${where}` : `Inspect ${scope.func}(), suspended${where}`}
                onClick={() => {
                  onSelect(scope.isLeaf ? null : scope.depth);
                }}
                className={cn(
                  "flex w-full cursor-pointer items-center gap-2 px-3 py-1 text-left font-mono text-xs transition-colors",
                  selected ? "bg-sky-950/40 text-sky-200" : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200",
                )}
              >
                <span className={cn("size-1.5 shrink-0 rounded-full", scope.isLeaf ? "bg-sky-400" : selected ? "bg-sky-300" : "bg-slate-600")} />
                <span className="truncate">{scope.func}()</span>
                {scope.line !== null && <span className="ml-auto shrink-0 text-[10px] text-slate-500">line {scope.line}</span>}
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function Locals({ frame, previous, scope }: { frame: ExecutionSnapshot | null; previous: ExecutionSnapshot | null; scope: FrameScope | null }) {
  const locals = scope ? Object.entries(scope.locals) : [];
  const before = frame && scope ? previousLocals(frame, previous, scope.depth) : null;
  const tracked = before !== null;
  // Value origins are proven in the leaf function's body only.
  const origins = frame && scope?.isLeaf ? frame.value_origins : {};
  const meta = scope ? (
    <>
      <span>{scope.func}()</span>
      {!scope.isLeaf && <span className="rounded border border-sky-500/40 bg-sky-950/50 px-1 text-[9px] uppercase text-sky-300">caller</span>}
    </>
  ) : undefined;

  return (
    <section className="flex min-h-0 flex-1 flex-col">
      <PanelHeading icon={<Variable className="size-3.5" />} title="Locals" meta={meta} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        {scope && !scope.isLeaf && (
          <p className="border-b border-line/40 px-3 py-1.5 text-[11px] text-slate-500">
            Suspended{scope.line === null ? "" : ` at line ${String(scope.line)}`}, waiting for its callee to return.
          </p>
        )}
        {frame && locals.length === 0 && <p className="px-3 py-2 text-xs text-slate-600">No variables in scope at this line.</p>}
        {!frame && <p className="px-3 py-2 text-xs text-slate-600">Run a program to inspect its frame.</p>}
        <table className="w-full border-collapse font-mono text-xs">
          <tbody>
            {frame &&
              locals.map(([name, value]) => {
                const prior: Scalar | undefined = before?.[name];
                const isNew = tracked && prior === undefined;
                const changed = tracked && prior !== undefined && prior !== value;
                const origin = origins[name];
                return (
                  <tr
                    // Re-keying on the step replays the pulse animation on every change.
                    key={changed || isNew ? `${name}@${String(frame.step)}` : name}
                    className={cn("border-b border-line/40", (changed || isNew) && "animate-change-pulse")}
                  >
                    <td className="w-[40%] max-w-0 truncate py-1 pl-3 pr-2 text-sky-300" title={name}>
                      {name}
                      {isNew && <span className="ml-1 text-[9px] uppercase text-emerald-400">new</span>}
                    </td>
                    <td className="max-w-0 truncate py-1 pr-3">
                      <ValueText value={value} />
                      {origin && (
                        <span className="ml-1.5 rounded border border-amber-500/40 bg-amber-950/50 px-1 text-[10px] text-amber-300" title={`${name} was loaded from ${origin.array}[${String(origin.index)}]`}>
                          ← {origin.array}[{origin.index}]
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
