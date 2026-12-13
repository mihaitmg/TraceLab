/**
 * The report as a format-neutral list of blocks. HTML, Markdown and LaTeX render the same
 * blocks, so the three documents state the same facts in the same order; each renderer
 * only escapes and lays out. Every string in a block is plain, unescaped text.
 */
import { formatCount } from "../../audit/auditModel";
import { describeWindow } from "../../controls/windowModel";
import { cacheSize } from "../../profile/profileModel";
import type { ReportData } from "../model/buildReport";
import type { SectionId } from "../model/reportTypes";
import { type Block, bytes, count, DASH, HEADINGS, rate, SECTION_NAMES, table, TITLE } from "./blockTypes";
import { appendixBlocks, auditBlocks, profileBlocks, traceBlocks } from "./sectionBlocks";

export type { Block } from "./blockTypes";

function summaryBlocks(data: ReportData): Block[] {
  const s = data.summary;
  const rows: [string, string][] = [["Exit status", s.exitStatus ?? DASH]];
  if (data.audit) {
    rows.push(["Memcheck errors", count(s.memcheckErrors)], ["Leaked bytes", bytes(s.leakedBytes)], ["Leak records", count(s.leakRecords)]);
  }
  if (data.trace) rows.push(["Peak tracked heap", bytes(s.peakHeapBytes)]);
  if (data.profile) {
    rows.push(["Instructions executed (Ir)", count(s.totalIr)], ["Hottest function (self Ir)", s.hotFunction ?? DASH]);
    if (data.profile.cache) {
      rows.push(["I1 miss rate (Simulated)", rate(s.i1MissRate)], ["D1 miss rate (Simulated)", rate(s.d1MissRate)], ["LL miss rate (Simulated)", rate(s.llMissRate)]);
    }
  }
  const blocks: Block[] = [{ kind: "heading", level: 2, text: HEADINGS.summary }];
  if (data.audit) blocks.push({ kind: "paragraph", text: `Memcheck verdict: ${data.audit.verdict.title}.${data.audit.verdict.detail ? ` ${data.audit.verdict.detail}` : ""}` });
  blocks.push({ kind: "facts", variant: "summary", rows });
  const partial = [data.trace?.partial ? "execution trace" : null, data.audit?.partial ? "memory audit" : null, data.profile?.partial ? "CPU & cache profile" : null].filter((x) => x !== null);
  if (partial.length > 0) blocks.push({ kind: "notice", tone: "warning", label: "Partial", text: `Partial results: the ${partial.join(", ")} did not cover the whole run; see the section notes.` });
  if (data.failures.length > 0) blocks.push({ kind: "notice", tone: "warning", label: "Not included", text: `${data.failures.map((f) => SECTION_NAMES[f.section]).join(", ")}: see "${HEADINGS.omitted}".` });
  return blocks;
}

function methodologyBlocks(data: ReportData): Block[] {
  const { meta, methodology: m } = data;
  const rows: [string, string][] = [
    ["Generated", meta.generatedAt],
    ["TraceLab version", meta.tracelabVersion],
    ["Source file", `${meta.sourceName} (${formatCount(data.source.lines)} lines)`],
    ["Source SHA-256", meta.sourceSha256],
    ["Compiler", `gcc ${meta.compileFlags.join(" ")}`],
    ["Program input (stdin)", data.source.stdin === "" ? "none" : `${formatCount(data.source.stdin.length)} characters (listed with the source)`],
  ];
  if (m.traceMode) rows.push(["Trace mode", m.traceMode === "over" ? "Step over (stops in main's frame only)" : "Step into (every line of user code)"], ["Recording window", describeWindow(m.window)]);
  if (m.bindNow !== null) rows.push(["LD_BIND_NOW", m.bindNow ? "on (dynamic symbols resolved before main)" : "off (lazy binding)"]);
  if (m.callGraphReliable !== null) rows.push(["Call graph reliable", m.callGraphReliable ? "yes" : "no (no on arm64 Valgrind)"]);
  if (meta.demo) rows.push(["Static demo", "yes: replayed from a bundled recording"]);
  const blocks: Block[] = [{ kind: "heading", level: 2, text: HEADINGS.methodology }, { kind: "facts", variant: "plain", rows }];
  if (m.cache) {
    blocks.push(
      table(
        "Simulated cache geometry, as reported by Callgrind",
        [["Level", "left"], ["Size", "right"], ["Line", "right"], ["Associativity", "right"]],
        m.cache.levels.map((l) => [l.name, cacheSize(l.size_bytes), cacheSize(l.line_bytes), `${String(l.associativity)}-way`]),
      ),
      { kind: "notice", tone: "note", label: "Simulated", text: "Every cache figure in this report is Simulated by Callgrind for the geometry above, not measured on your CPU." },
    );
  }
  return blocks;
}

function sourceBlocks(data: ReportData): Block[] {
  const blocks: Block[] = [
    { kind: "heading", level: 2, text: HEADINGS.source },
    { kind: "code", language: "c", text: data.source.code, lineNumbers: true, caption: data.meta.sourceName },
  ];
  if (data.source.stdin !== "") blocks.push({ kind: "code", language: "text", text: data.source.stdin, lineNumbers: false, caption: "Program input (stdin)" });
  return blocks;
}

function omittedBlocks(data: ReportData): Block[] {
  const rows = data.failures.map((f) => [SECTION_NAMES[f.section], f.title, f.detail]);
  const present: Record<SectionId, boolean> = { source: true, trace: data.trace !== null, audit: data.audit !== null, profile: data.profile !== null };
  for (const id of data.options.sections) {
    if (!present[id] && !data.failures.some((f) => f.section === id)) rows.push([SECTION_NAMES[id], "Not run", data.meta.demo ? "Needs the TraceLab backend." : "No result was available."]);
  }
  if (rows.length === 0) return [];
  return [{ kind: "heading", level: 2, text: HEADINGS.omitted }, table(null, [["Section", "left"], ["Reason", "left"], ["Detail", "left"]], rows)];
}

export function reportBlocks(data: ReportData): Block[] {
  const want = (id: SectionId) => data.options.sections.has(id);
  return [
    ...summaryBlocks(data),
    ...methodologyBlocks(data),
    ...(want("source") ? sourceBlocks(data) : []),
    ...(data.trace ? traceBlocks(data.trace) : []),
    ...(data.audit ? auditBlocks(data.audit) : []),
    ...(data.profile ? profileBlocks(data.profile) : []),
    ...omittedBlocks(data),
    ...appendixBlocks(data),
  ];
}

/** The document title: `TraceLab analysis report — main.c`. */
export function reportTitle(data: ReportData): string {
  return `${TITLE} — ${data.meta.sourceName}`;
}
