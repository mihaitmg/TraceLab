/** A collapsible block of raw text (program output, a tool's report); disabled when empty. */
import { ChevronDown, ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";

export function OutputDrawer({ title, text, icon }: { title: string; text: string; icon?: ReactNode }) {
  const [open, setOpen] = useState(false);
  const empty = text.trim() === "";
  return (
    <section className="overflow-hidden rounded-lg border border-line bg-panel">
      <button
        type="button"
        aria-expanded={open}
        disabled={empty}
        onClick={() => {
          setOpen((v) => !v);
        }}
        className="flex w-full cursor-pointer items-center gap-2 px-3 py-2 text-left font-mono text-xs font-semibold text-slate-300 transition-colors hover:bg-panel-raised disabled:cursor-default disabled:text-slate-500 disabled:hover:bg-transparent"
      >
        {open ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
        {icon}
        <span>{title}</span>
        {empty && <span className="ml-auto font-normal">(empty)</span>}
      </button>
      {open && !empty && <pre className="max-h-96 overflow-auto whitespace-pre-wrap border-t border-line bg-canvas p-3 font-mono text-[11px] leading-relaxed text-slate-300">{text}</pre>}
    </section>
  );
}
