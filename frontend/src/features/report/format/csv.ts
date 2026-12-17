/**
 * The report as tidy CSV tables in one stored ZIP: one schema per file, one observation
 * per row, raw numbers (no thousands separators or units), so each file loads unchanged
 * into pandas, R, Excel or pgfplotstable. Cells a figure cannot honestly fill (calls on
 * an unreliable call graph, misses without a simulated cache) are left empty.
 */
import type { ReportData } from "../model/buildReport";
import { irPerCall } from "../../profile/profileModel";
import { csvCell } from "./escape";
import { storedZip } from "./zip";

export type CsvValue = string | number | null;

export interface CsvTable {
  name: string;
  header: string[];
  rows: CsvValue[][];
}

const round = (value: number, digits = 6) => Number(value.toFixed(digits));

function summaryRows(data: ReportData): CsvValue[][] {
  const s = data.summary;
  const rows: CsvValue[][] = [
    ["report", "generated_at", data.meta.generatedAt, null],
    ["report", "tracelab_version", data.meta.tracelabVersion, null],
    ["source", "file", data.meta.sourceName, null],
    ["source", "sha256", data.meta.sourceSha256, null],
    ["source", "lines", data.source.lines, "lines"],
    ["source", "compile_flags", `gcc ${data.meta.compileFlags.join(" ")}`, null],
    ["summary", "exit_status", s.exitStatus, null],
  ];
  if (data.trace) {
    rows.push(
      ["trace", "trace_mode", data.trace.mode, null],
      ["trace", "recorded_steps", data.trace.steps, "steps"],
      ["trace", "peak_heap", s.peakHeapBytes, "bytes"],
      ["trace", "recorded_stop_coverage", round(data.trace.coverage.percent, 3), "percent"],
      ["trace", "total_allocs", data.trace.allocator.totalAllocs, "blocks"],
      ["trace", "total_frees", data.trace.allocator.totalFrees, "blocks"],
      ["trace", "bytes_allocated", data.trace.allocator.totalBytes, "bytes"],
    );
  }
  if (data.audit) rows.push(["audit", "memcheck_errors", s.memcheckErrors, "occurrences"], ["audit", "lost_bytes", s.leakedBytes, "bytes"], ["audit", "leak_records", s.leakRecords, "records"]);
  if (data.profile) {
    const p = data.profile;
    rows.push(["profile", "total_ir", p.totals.ir, "instructions"], ["profile", "user_ir_share", round(p.userShare.user, 4), "percent"], ["profile", "hot_function", s.hotFunction, null]);
    rows.push(["profile", "ld_bind_now", String(p.bindNow), null], ["profile", "call_graph_reliable", String(p.callGraphReliable), null]);
    if (p.cache) {
      for (const key of Object.keys(p.totals) as (keyof typeof p.totals)[]) {
        // Reads and writes are counted; misses come from the cache simulation.
        rows.push([key === "ir" || key === "dr" || key === "dw" ? "profile" : "cache_simulated", key, p.totals[key], "events"]);
      }
      rows.push(
        ["profile", "i1_miss_rate_simulated", round(p.cache.rates.i1), "fraction"],
        ["profile", "d1_miss_rate_simulated", round(p.cache.rates.d1), "fraction"],
        ["profile", "ll_miss_rate_simulated", round(p.cache.rates.ll), "fraction"],
        ["profile", "read_write_ratio", p.cache.readWriteRatio === null ? null : round(p.cache.readWriteRatio), "ratio"],
      );
      for (const level of p.cache.geometry.levels) {
        rows.push(["cache_simulated", `${level.name.toLowerCase()}_size`, level.size_bytes, "bytes"], ["cache_simulated", `${level.name.toLowerCase()}_line`, level.line_bytes, "bytes"], ["cache_simulated", `${level.name.toLowerCase()}_ways`, level.associativity, "ways"]);
      }
    }
  }
  return rows;
}

export function csvTables(data: ReportData): CsvTable[] {
  const tables: CsvTable[] = [{ name: "summary.csv", header: ["section", "metric", "value", "unit"], rows: summaryRows(data) }];
  const full = data.appendices.fullTables;
  const p = data.profile;
  if (p) {
    const reliable = p.callGraphReliable;
    const cache = p.cache !== null;
    const functions = full ? p.allFunctions : p.allFunctions.filter((f) => f.isUser);
    tables.push({
      name: "functions.csv",
      header: ["function", "file", "is_user", "calls", "self_ir", "inclusive_ir", "self_ir_pct", "ir_per_call", "self_dr", "self_dw", ...["i1mr", "d1mr", "d1mw", "ilmr", "dlmr", "dlmw"].map((c) => `self_${c}_simulated`)],
      rows: functions.map((f) => {
        const perCall = irPerCall(f.self.ir, f.calls);
        const miss = (value: number) => (cache ? value : null);
        return [
          f.name,
          f.file,
          String(f.isUser),
          reliable ? f.calls : null,
          f.self.ir,
          reliable ? f.inclusive.ir : null,
          round(f.selfPercent, 4),
          reliable && perCall !== null ? round(perCall, 3) : null,
          miss(f.self.dr),
          miss(f.self.dw),
          miss(f.self.i1mr),
          miss(f.self.d1mr),
          miss(f.self.d1mw),
          miss(f.self.ilmr),
          miss(f.self.dlmr),
          miss(f.self.dlmw),
        ];
      }),
    });
    const lines = full ? p.allLines : p.allLines.slice(0, p.hotLines.length);
    tables.push({
      name: "hot_lines.csv",
      header: ["file", "line", "function", "self_ir", "self_ir_pct", "source"],
      rows: lines.map((l) => [l.file, l.line, l.name, l.self.ir, round(l.selfPercent, 4), l.snippet]),
    });
  }
  if (data.trace) {
    tables.push({ name: "heap_series.csv", header: ["step", "line", "live_bytes", "leaked_bytes"], rows: data.trace.heapPoints.map((pt) => [pt.step, pt.line, pt.liveBytes, pt.leakedBytes]) });
  }
  if (data.audit) {
    tables.push({
      name: "audit_findings.csv",
      header: ["kind", "label", "file", "line", "function", "occurrences", "bytes_leaked", "what"],
      rows: data.audit.findings.map((f) => [f.kind, f.label, f.file, f.line > 0 ? f.line : null, f.function, f.occurrences, f.bytesLeaked, f.what]),
    });
    tables.push({ name: "leaks.csv", header: ["category", "bytes", "blocks"], rows: data.audit.leaks.map((l) => [l.key, l.bytes, l.blocks]) });
    tables.push({
      name: "heap_sites.csv",
      header: ["file", "line", "function", "allocs", "allocated_bytes", "freed_bytes", "freed_blocks", "in_use_at_exit_bytes", "in_use_at_exit_blocks", "callees"],
      rows: data.audit.siteCosts.map((s) => [s.file, s.line, s.function, s.total_blocks, s.total_bytes, s.freed_bytes, s.freed_blocks, s.cur_bytes, s.cur_blocks, s.callees.join(" ")]),
    });
  }
  return tables.filter((t) => t.rows.length > 0);
}

/** One table as RFC 4180 text: CRLF line ends, UTF-8 without BOM, text cells guarded. */
export function tableCsv(table: CsvTable): string {
  const line = (cells: readonly CsvValue[]) => cells.map((v) => csvCell(v, typeof v === "number")).join(",");
  return [line(table.header), ...table.rows.map(line)].map((l) => `${l}\r\n`).join("");
}

export function renderCsvZip(data: ReportData, date: Date = new Date(data.meta.generatedAt)): Uint8Array<ArrayBuffer> {
  const encoder = new TextEncoder();
  return storedZip(csvTables(data).map((t) => ({ name: t.name, data: encoder.encode(tableCsv(t)) })), date);
}
