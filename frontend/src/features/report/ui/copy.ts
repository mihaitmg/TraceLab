/** Dialog copy shared by its components. */
import type { SectionId } from "../model/reportTypes";

export const SECTION_LABELS: Readonly<Record<SectionId, string>> = {
  source: "Source & methodology",
  trace: "Execution trace (GDB)",
  audit: "Memory audit (Memcheck)",
  profile: "CPU & cache (Callgrind)",
};
