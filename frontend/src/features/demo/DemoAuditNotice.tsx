import { ExternalLink, ShieldAlert } from "lucide-react";
import { REPOSITORY_URL } from "../../lib/demoMode";
import { DEMO_AUDIT_BODY, DEMO_AUDIT_TITLE, quickstartUrl } from "./demoCopy";

/** The Memory audit tab of the static demo: Memcheck needs the backend, so no request is made. */
export function DemoAuditNotice() {
  return (
    <div className="flex min-h-0 flex-1 items-center justify-center p-6">
      <div className="max-w-md rounded-lg border border-line bg-panel p-5 text-center">
        <ShieldAlert className="mx-auto mb-3 size-6 text-rose-300" />
        <h2 className="text-sm font-semibold text-slate-100">{DEMO_AUDIT_TITLE}</h2>
        <p className="mt-2 text-xs leading-relaxed text-slate-400">{DEMO_AUDIT_BODY}</p>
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
