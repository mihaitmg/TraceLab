/** The blocks of the analysis sections (trace, audit, profile) and of the appendices. */
import type { ValgrindFrame } from "../../../api/contracts";
import { formatBytes, formatCount } from "../../audit/auditModel";
import { formatPercent, formatPerCall, irPerCall, l1Misses, llMisses, type FunctionRow } from "../../profile/profileModel";
import type { AuditSection } from "../model/auditAnalytics";
import type { ReportData, TraceSection } from "../model/buildReport";
import type { ProfileSection } from "../model/profileAnalytics";
import type { HeapSeries } from "../model/traceAnalytics";
import { type Align, type Block, bytes, count, DASH, HEADINGS, rate, table, type TableBlock } from "./blockTypes";

/** Rows of the heap figure's data table: at most `max`, evenly spread, the peak always kept. */
export const FIGURE_TABLE_ROWS = 20;

function heapTable(series: HeapSeries, max = FIGURE_TABLE_ROWS): TableBlock {
  const points = series.points;
  const stride = Math.max(1, Math.ceil(points.length / max));
  const picked = points.filter((_, i) => i % stride === 0);
  // An off-curve peak's step holds fewer bytes: only a peak a stop held is a row to keep.
  const peak = series.peak?.atStop ? points.find((p) => p.step === series.peak?.step) : undefined;
  if (peak && !picked.includes(peak)) picked.push(peak);
  picked.sort((a, b) => a.step - b.step);
  const caption = points.length > picked.length ? `Heap data, ${String(picked.length)} of ${String(points.length)} plotted stops (the CSV export has every one)` : "Heap data";
  return table(
    caption,
    [["Step", "right"], ["Line", "right"], ["Live bytes", "right"], ["Leaked bytes", "right"]],
    picked.map((p) => [formatCount(p.step), String(p.line), formatCount(p.liveBytes), formatCount(p.leakedBytes)]),
  );
}

/** The peak as the heap chart labels it: at its stop, or between recorded stops. */
function peakText(peak: HeapSeries["peak"]): string {
  if (!peak) return DASH;
  return `${formatBytes(peak.bytes)} ${peak.atStop ? `at step ${formatCount(peak.step)}` : "(between recorded stops)"}`;
}

function ranges(list: { startLine: number; endLine: number }[]): string {
  return list.map((r) => (r.startLine === r.endLine ? String(r.startLine) : `${String(r.startLine)}–${String(r.endLine)}`)).join(", ");
}

export function traceBlocks(t: TraceSection): Block[] {
  const blocks: Block[] = [
    { kind: "heading", level: 2, text: HEADINGS.trace },
    {
      kind: "facts",
      variant: "plain",
      rows: [
        ["Recorded steps", formatCount(t.steps)],
        ["Trace mode", t.mode === "over" ? "Step over" : "Step into"],
        ["Run ended", t.exit],
      ],
    },
  ];
  if (t.partial) blocks.push({ kind: "notice", tone: "warning", label: "Partial", text: t.partial });
  blocks.push({
    kind: "figure",
    figure: "heap",
    caption: `Tracked heap over the recorded steps${t.heap.downsampled ? " (downsampled; each point keeps the highest stop of its run)" : ""}.`,
    data: heapTable(t.heap),
  });
  const a = t.allocator;
  blocks.push(
    { kind: "heading", level: 3, text: "Allocator statistics" },
    table(
      null,
      [["Metric", "left"], ["Value", "right"]],
      [
        ["Allocations", formatCount(a.totalAllocs)],
        ["Frees", formatCount(a.totalFrees)],
        ["Bytes allocated", formatBytes(a.totalBytes)],
        ["Average block", a.avgBlockBytes === null ? DASH : `${a.avgBlockBytes.toFixed(1)} B`],
        ["Largest tracked block", bytes(a.maxBlockBytes)],
        ["Peak tracked heap", peakText(t.heap.peak)],
        ["Live blocks at the last stop", formatCount(a.liveBlocksAtExit)],
        ["Leaked blocks at the last stop", formatCount(a.leakedBlocksAtExit)],
        ["Leak check", a.leakCheck ?? DASH],
      ],
    ),
  );
  const c = t.coverage;
  blocks.push(
    { kind: "heading", level: 3, text: HEADINGS.coverage },
    {
      kind: "paragraph",
      text: `${formatCount(c.hitLines)} of ${formatCount(c.candidateLines)} code lines inside function bodies (${c.percent.toFixed(1)}%) were reached by at least one recorded stop. This counts lines GDB stopped at; it is not branch or statement coverage.`,
    },
  );
  if (c.untouched.length > 0) blocks.push({ kind: "paragraph", text: `Lines no recorded stop reached: ${ranges(c.untouched)}.` });
  for (const caveat of c.caveats) blocks.push({ kind: "notice", tone: "note", label: "Note", text: caveat });
  return blocks;
}

export function auditBlocks(a: AuditSection): Block[] {
  const blocks: Block[] = [
    { kind: "heading", level: 2, text: HEADINGS.audit },
    { kind: "paragraph", text: `${a.verdict.title}.${a.verdict.detail ? ` ${a.verdict.detail}` : ""}` },
    { kind: "facts", variant: "plain", rows: [["Memory errors (occurrences)", formatCount(a.errorCount)], ["Lost bytes (definitely, indirectly, possibly)", formatBytes(a.lostBytes)], ["Run ended", a.exit]] },
  ];
  if (a.partial) blocks.push({ kind: "notice", tone: "warning", label: "Partial", text: a.partial });
  blocks.push(table("Leak breakdown", [["Category", "left"], ["Bytes", "right"], ["Blocks", "right"]], a.leaks.map((l) => [l.label, formatBytes(l.bytes), formatCount(l.blocks)])));
  if (a.byKind.length > 0) {
    blocks.push(table("Findings by kind", [["Kind", "left"], ["Records", "right"], ["Occurrences", "right"]], a.byKind.map((k) => [k.label, formatCount(k.records), formatCount(k.occurrences)])));
    blocks.push(
      table(
        "Findings",
        [["Kind", "left"], ["Location", "left"], ["Function", "left"], ["Occurrences", "right"], ["Leaked", "right"], ["Message", "left"]],
        a.findings.map((f) => [f.label, f.line > 0 ? `${f.file}:${String(f.line)}` : DASH, f.function || DASH, formatCount(f.occurrences), f.bytesLeaked > 0 ? formatBytes(f.bytesLeaked) : DASH, f.what]),
        true,
      ),
    );
  }
  if (a.sites.length > 0) {
    blocks.push(
      table(
        "Allocation sites",
        [["Line", "right"], ["Function", "left"], ["Allocations", "right"], ["Allocated", "right"], ["Freed", "right"], ["In use at exit", "right"], ["Via", "left"]],
        a.sites.map((s) => [String(s.line), s.fn || DASH, s.allocs, s.allocated, s.freed, s.inUseAtExit, s.callees || DASH]),
        true,
      ),
    );
  }
  return blocks;
}

function functionTable(caption: string, rows: FunctionRow[], p: ProfileSection, withScope: boolean, long = false): TableBlock {
  const columns: [string, Align][] = [["Function", "left"]];
  if (withScope) columns.push(["Scope", "left"]);
  columns.push(["Self Ir", "right"], ["Self %", "right"]);
  if (p.callGraphReliable) columns.push(["Calls", "right"], ["Ir / call", "right"], ["Inclusive Ir", "right"]);
  if (p.cache) columns.push(["L1 misses (Simulated)", "right"], ["LL misses (Simulated)", "right"]);
  return table(
    caption,
    columns,
    rows.map((r) => {
      const cells = [r.name];
      if (withScope) cells.push(r.isUser ? "your code" : r.isStartup ? "start-up" : "library");
      cells.push(formatCount(r.self.ir), formatPercent(r.selfPercent));
      if (p.callGraphReliable) {
        const perCall = irPerCall(r.self.ir, r.calls);
        cells.push(formatCount(r.calls), perCall === null ? DASH : formatPerCall(perCall), formatCount(r.inclusive.ir));
      }
      if (p.cache) cells.push(formatCount(l1Misses(r.self)), formatCount(llMisses(r.self)));
      return cells;
    }),
    long,
  );
}

function lineTable(caption: string, rows: ProfileSection["allLines"], long = false): TableBlock {
  return table(
    caption,
    [["Line", "right"], ["Function", "left"], ["Self Ir", "right"], ["Self %", "right"], ["Source", "left"]],
    rows.map((r) => [String(r.line), r.name, formatCount(r.self.ir), formatPercent(r.selfPercent), r.snippet]),
    long,
  );
}

const COUNTERS: [keyof ProfileSection["totals"], string, string][] = [
  ["ir", "Ir", "Instructions executed"],
  ["dr", "Dr", "Data reads"],
  ["dw", "Dw", "Data writes"],
  ["i1mr", "I1mr", "L1 instruction-cache read misses (Simulated)"],
  ["d1mr", "D1mr", "L1 data-cache read misses (Simulated)"],
  ["d1mw", "D1mw", "L1 data-cache write misses (Simulated)"],
  ["ilmr", "ILmr", "Last-level instruction read misses (Simulated)"],
  ["dlmr", "DLmr", "Last-level data read misses (Simulated)"],
  ["dlmw", "DLmw", "Last-level data write misses (Simulated)"],
];

export function profileBlocks(p: ProfileSection): Block[] {
  const blocks: Block[] = [
    { kind: "heading", level: 2, text: HEADINGS.profile },
    {
      kind: "facts",
      variant: "plain",
      rows: [
        ["Instructions executed (Ir)", formatCount(p.totals.ir)],
        ["In your code", formatPercent(p.userShare.user)],
        ["Hottest function (self Ir)", p.hotFunction ? `${p.hotFunction.name} — ${formatCount(p.hotFunction.selfIr)} Ir (${formatPercent(p.hotFunction.percent)})` : DASH],
        ["Run ended", p.exit],
      ],
    },
  ];
  for (const notice of p.notices) {
    const partial = notice.startsWith("Partial");
    blocks.push({ kind: "notice", tone: partial ? "warning" : "note", label: partial ? "Partial" : "Note", text: notice });
  }
  blocks.push({
    kind: "figure",
    figure: "cost",
    caption: "Share of all executed instructions spent in your code and in libraries.",
    data: table("Instruction share", [["Code", "left"], ["Share of Ir", "right"]], [["Your code", `${p.userShare.user.toFixed(1)}%`], ["Library", `${p.userShare.library.toFixed(1)}%`]]),
  });
  blocks.push(functionTable(`Your functions by self instructions (top ${String(p.functions.length)})`, p.functions, p, false));
  if (p.hotLines.length > 0) blocks.push(lineTable(`Hot lines (top ${String(p.hotLines.length)})`, p.hotLines));
  const counters = p.cache ? COUNTERS : COUNTERS.slice(0, 1);
  blocks.push(table("Event counters (whole run)", [["Event", "left"], ["Meaning", "left"], ["Count", "right"]], counters.map(([key, name, meaning]) => [name, meaning, formatCount(p.totals[key])])));
  if (p.cache) {
    const r = p.cache.rates;
    blocks.push(
      table(
        "Simulated miss rates",
        [["Rate", "left"], ["Value", "right"], ["Definition", "left"]],
        [
          ["I1 miss rate (Simulated)", rate(r.i1), "I1mr / Ir"],
          ["D1 miss rate (Simulated)", rate(r.d1), "(D1mr + D1mw) / (Dr + Dw)"],
          ["LL miss rate (Simulated)", rate(r.ll), "(ILmr + DLmr + DLmw) / (Ir + Dr + Dw)"],
          ["L1 miss rate, all references (Simulated)", rate(r.l1Combined), "(I1mr + D1mr + D1mw) / (Ir + Dr + Dw)"],
          ["Read/write ratio", p.cache.readWriteRatio === null ? DASH : p.cache.readWriteRatio.toFixed(2), "Dr / Dw"],
        ],
      ),
      { kind: "paragraph", text: `${p.cache.geometryText}.` },
    );
  }
  return blocks;
}

function frameLine(f: ValgrindFrame): string {
  const where = f.file && f.line > 0 ? `${f.file}:${String(f.line)}` : "(library)";
  return `${f.ip}  ${f.fn || "???"}  ${where}`;
}

export function stackText(finding: AuditSection["findings"][number]): string {
  const lines = finding.stack.map((f) => `  at ${frameLine(f)}`);
  for (const aux of finding.aux) {
    lines.push(aux.text, ...aux.stack.map((f) => `  at ${frameLine(f)}`));
  }
  return lines.join("\n");
}

export function appendixBlocks(data: ReportData): Block[] {
  const blocks: Block[] = [];
  const p = data.profile;
  if (data.appendices.fullTables && p) {
    blocks.push({ kind: "heading", level: 2, text: HEADINGS.fullTables });
    blocks.push(functionTable(`Every function, libraries included (${formatCount(p.allFunctions.length)})`, p.allFunctions, p, true, true));
    if (p.functionsDropped > 0) blocks.push({ kind: "notice", tone: "note", label: "Note", text: `${formatCount(p.functionsDropped)} smaller library functions were not reported by the backend.` });
    blocks.push(lineTable(`Every line of your code with a cost (${formatCount(p.allLines.length)})`, p.allLines, true));
  }
  const a = data.audit;
  if (data.appendices.stackTraces && a && a.findings.length > 0) {
    blocks.push({ kind: "heading", level: 2, text: HEADINGS.stackTraces });
    a.findings.forEach((f, i) => {
      blocks.push(
        { kind: "heading", level: 3, text: `${String(i + 1)}. ${f.label}${f.line > 0 ? ` at ${f.file}:${String(f.line)}` : ""}` },
        { kind: "paragraph", text: `${f.what}${f.occurrences > 1 ? ` (${count(f.occurrences)} occurrences)` : ""}` },
        { kind: "code", language: "text", text: stackText(f), lineNumbers: false, caption: null },
      );
    });
  }
  const logs = data.appendices.rawLogs;
  if (logs && logs.length > 0) {
    blocks.push({ kind: "heading", level: 2, text: HEADINGS.rawLogs });
    for (const log of logs) blocks.push({ kind: "heading", level: 3, text: log.label }, { kind: "code", language: "text", text: log.text, lineNumbers: false, caption: null });
  }
  return blocks;
}
