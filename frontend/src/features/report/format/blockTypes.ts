/** The block vocabulary of a report and the value formatting every renderer shares. */
import { formatBytes, formatCount } from "../../audit/auditModel";
import type { SectionId } from "../model/reportTypes";

export type Align = "left" | "right";

export interface TableBlock {
  kind: "table";
  caption: string | null;
  columns: { label: string; align: Align }[];
  rows: string[][];
  /** An appendix table that may run over several pages. */
  long?: boolean;
}

export type FigureId = "heap" | "cost";

export type Block =
  | { kind: "heading"; level: 1 | 2 | 3; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "notice"; tone: "note" | "warning"; label: string; text: string }
  | { kind: "facts"; variant: "summary" | "plain"; rows: [string, string][] }
  | TableBlock
  | { kind: "code"; language: "c" | "text"; text: string; lineNumbers: boolean; caption: string | null }
  | { kind: "figure"; figure: FigureId; caption: string; data: TableBlock };

export const TITLE = "TraceLab analysis report";
export const DASH = "—";

export const HEADINGS = {
  summary: "Executive summary",
  methodology: "Methodology & reproducibility",
  source: "Source code",
  trace: "Execution trace (GDB)",
  coverage: "Recorded-stop coverage",
  audit: "Memory audit (Memcheck)",
  profile: "CPU & cache profile (Callgrind)",
  omitted: "Sections not included",
  fullTables: "Appendix A — Full function & line tables",
  stackTraces: "Appendix B — Complete Memcheck stack traces",
  rawLogs: "Appendix C — Raw program output & Valgrind logs",
} as const;

export const SECTION_NAMES: Readonly<Record<SectionId, string>> = {
  source: HEADINGS.source,
  trace: HEADINGS.trace,
  audit: HEADINGS.audit,
  profile: HEADINGS.profile,
};

export function rate(value: number | null): string {
  return value === null ? DASH : `${(value * 100).toFixed(2)}%`;
}

export function count(value: number | null): string {
  return value === null ? DASH : formatCount(value);
}

export function bytes(value: number | null): string {
  return value === null ? DASH : formatBytes(value);
}

export function table(caption: string | null, columns: [string, Align][], rows: string[][], long = false): TableBlock {
  return { kind: "table", caption, columns: columns.map(([label, align]) => ({ label, align })), rows, ...(long ? { long } : {}) };
}
