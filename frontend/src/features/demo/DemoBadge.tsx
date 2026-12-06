import { Info } from "lucide-react";
import { REPOSITORY_URL } from "../../lib/demoMode";
import { DEMO_BADGE_LABEL, DEMO_BADGE_TITLE, quickstartUrl } from "./demoCopy";

/** Header badge of the static demo: what this page is, and where the full app is. */
export function DemoBadge() {
  return (
    <a
      href={quickstartUrl(REPOSITORY_URL)}
      target="_blank"
      rel="noopener noreferrer"
      title={DEMO_BADGE_TITLE}
      className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/50 bg-amber-950/40 px-2.5 py-1 font-mono text-[11px] text-amber-200 hover:border-amber-400 hover:bg-amber-900/50"
    >
      <Info className="size-3.5" />
      {DEMO_BADGE_LABEL}
    </a>
  );
}
