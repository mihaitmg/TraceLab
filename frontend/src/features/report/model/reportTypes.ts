/** Identifiers shared by the report model, its formatters and the export dialog. */

export type SectionId = "source" | "trace" | "audit" | "profile";
export type AppendixId = "fullTables" | "stackTraces" | "rawLogs";
export type ExportFormat = "pdf" | "html" | "latex" | "markdown" | "csv" | "json" | "sarif";

export const SECTION_IDS: readonly SectionId[] = ["source", "trace", "audit", "profile"];

/** The sections each appendix draws on: it is offered while one of them is selected. */
const APPENDIX_SECTIONS: Readonly<Record<AppendixId, readonly SectionId[]>> = {
  fullTables: ["profile"],
  stackTraces: ["audit"],
  rawLogs: ["trace", "audit", "profile"],
};

export function appendixOffered(id: AppendixId, sections: ReadonlySet<SectionId>): boolean {
  return APPENDIX_SECTIONS[id].some((section) => sections.has(section));
}

/** Where a section stands before an export: ready to use, or what an export would do. */
export type SectionStatus =
  | { kind: "ready"; partial: string | null }
  | { kind: "outdated"; reason: string }
  | { kind: "missing" }
  | { kind: "needsBackend" }
  | { kind: "running" }
  | { kind: "failed"; title: string; detail: string };

/** The run options of a Callgrind profile the report asks for. */
export interface ProfileRunOptions {
  simulateCache: boolean;
  bindNow: boolean;
}
