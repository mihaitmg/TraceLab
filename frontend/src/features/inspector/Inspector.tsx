/**
 * Call stack and the locals of the current frame. Locals are already scope-filtered by
 * the backend (declaration line, lexical block, initializer executed), so nothing here
 * guesses which variables are live: it only diffs values against the previous stop.
 */
import { Layers, Variable } from "lucide-react";
import type { ExecutionSnapshot, Scalar } from "../../api/contracts";
import { ValueText } from "../../components/ValueText";
import { cn } from "../../lib/cn";
import { selectCurrentFrame, selectPreviousFrame, useTrace } from "../../session/traceStore";

export function Inspector() {
  const frame = useTrace(selectCurrentFrame);
  const previous = useTrace(selectPreviousFrame);
  return (
    <aside className="flex h-full min-h-0 flex-col overflow-hidden bg-panel">
      <CallStack frame={frame} />
      <Locals frame={frame} previous={previous} />
    </aside>
  );
}

function PanelHeading({ icon, title, meta }: { icon: React.ReactNode; title: string; meta?: string | undefined }) {
  return (
    <h2 className="flex h-8 shrink-0 items-center gap-1.5 border-b border-line/70 px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
      {icon}
      <span>{title}</span>
      {meta && <span className="ml-auto font-mono normal-case tracking-normal text-slate-500">{meta}</span>}
    </h2>
  );
}

function CallStack({ frame }: { frame: ExecutionSnapshot | null }) {
  const stack = frame ? [...frame.call_stack].reverse() : [];
  return (
    <section className="flex max-h-[40%] shrink-0 flex-col border-b border-line">
      <PanelHeading icon={<Layers className="size-3.5" />} title="Call stack" meta={frame ? `depth ${frame.call_stack.length}` : undefined} />
      <ol className="min-h-0 overflow-y-auto py-1">
        {stack.length === 0 && <li className="px-3 py-2 text-xs text-slate-600">Not running.</li>}
        {stack.map((fn, i) => (
          <li
            key={`${String(stack.length - i)}-${fn}`}
            className={cn("flex items-center gap-2 px-3 py-1 font-mono text-xs", i === 0 ? "bg-sky-950/40 text-sky-200" : "text-slate-400")}
          >
            <span className={cn("size-1.5 shrink-0 rounded-full", i === 0 ? "bg-sky-400" : "bg-slate-600")} />
            <span className="truncate">{fn}()</span>
            {i === 0 && frame && <span className="ml-auto shrink-0 text-[10px] text-slate-500">line {frame.line}</span>}
          </li>
        ))}
      </ol>
    </section>
  );
}

function Locals({ frame, previous }: { frame: ExecutionSnapshot | null; previous: ExecutionSnapshot | null }) {
  const locals = frame ? Object.entries(frame.stack_frames.locals) : [];
  const sameFunction =
    frame !== null &&
    previous?.call_stack.length === frame.call_stack.length &&
    previous.call_stack.at(-1) === frame.call_stack.at(-1);
  const before = sameFunction ? previous.stack_frames.locals : {};
  const origins = frame?.value_origins ?? {};

  return (
    <section className="flex min-h-0 flex-1 flex-col">
      <PanelHeading icon={<Variable className="size-3.5" />} title="Locals" meta={frame ? `${frame.call_stack.at(-1) ?? ""}()` : undefined} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        {frame && locals.length === 0 && <p className="px-3 py-2 text-xs text-slate-600">No variables in scope at this line.</p>}
        {!frame && <p className="px-3 py-2 text-xs text-slate-600">Run a program to inspect its frame.</p>}
        <table className="w-full border-collapse font-mono text-xs">
          <tbody>
            {locals.map(([name, value]) => {
              const prior: Scalar | undefined = before[name];
              const isNew = sameFunction && prior === undefined;
              const changed = sameFunction && prior !== undefined && prior !== value;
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
