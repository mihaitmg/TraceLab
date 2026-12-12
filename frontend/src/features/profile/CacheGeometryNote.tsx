/**
 * What the cache numbers describe: a cache Valgrind simulates with a fixed geometry,
 * never the host CPU's. The geometry shown is the one the backend reports it simulated.
 */
import type { CacheGeometry } from "../../api/contracts";
import { geometryText } from "./profileModel";

export function CacheGeometryNote({ geometry }: { geometry: CacheGeometry | null }) {
  return (
    <p className="font-mono text-[10px] text-slate-500" data-testid="cache-geometry">
      {geometry ? geometryText(geometry) : "Simulated cache, not your CPU: a fixed geometry the backend reports with the profile"}
    </p>
  );
}
