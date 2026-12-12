import { ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import { REPOSITORY_URL } from "../../lib/demoMode";
import { quickstartUrl } from "./demoCopy";

/** A static-demo tab whose feature needs the backend: it explains, and no request is made. */
export function DemoBackendNotice({ icon, title, body }: { icon: ReactNode; title: string; body: string }) {
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center p-6">
      <div className="max-w-md rounded-lg border border-line bg-panel p-5 text-center">
        <div className="mx-auto mb-3 flex justify-center">{icon}</div>
        <h2 className="text-sm font-semibold text-slate-100">{title}</h2>
        <p className="mt-2 text-xs leading-relaxed text-slate-400">{body}</p>
        <a
          href={quickstartUrl(REPOSITORY_URL)}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-4 inline-flex items-center gap-1.5 rounded-md border border-sky-600/60 bg-sky-950/70 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-900"
        >
          <ExternalLink className="size-3.5" /> Quickstart
        </a>
      </div>
    </div>
  );
}
