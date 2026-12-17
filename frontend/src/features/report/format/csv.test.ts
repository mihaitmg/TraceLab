import { describe, expect, it } from "vitest";
import { buildReport } from "../model/buildReport";
import { profileResult } from "../testing/fixtures";
import { fullReport, hostileReport, META, reportInput } from "../testing/reports";
import { csvTables, renderCsvZip, tableCsv } from "./csv";
import { crc32, storedZip } from "./zip";

const bytes = (text: string) => new TextEncoder().encode(text);

function u32(data: Uint8Array, at: number): number {
  return new DataView(data.buffer, data.byteOffset).getUint32(at, true);
}

function u16(data: Uint8Array, at: number): number {
  return new DataView(data.buffer, data.byteOffset).getUint16(at, true);
}

/** Entries of a stored ZIP, read back from its central directory. */
function readZip(zip: Uint8Array): { name: string; crc: number; data: Uint8Array }[] {
  const eocd = zip.length - 22;
  expect(u32(zip, eocd)).toBe(0x06054b50);
  const count = u16(zip, eocd + 10);
  let at = u32(zip, eocd + 16);
  const entries = [];
  for (let i = 0; i < count; i++) {
    expect(u32(zip, at)).toBe(0x02014b50);
    const crc = u32(zip, at + 16);
    const size = u32(zip, at + 20);
    const nameLength = u16(zip, at + 28);
    const offset = u32(zip, at + 42);
    const name = new TextDecoder().decode(zip.slice(at + 46, at + 46 + nameLength));
    const local = offset + 30 + u16(zip, offset + 26) + u16(zip, offset + 28);
    entries.push({ name, crc, data: zip.slice(local, local + size) });
    at += 46 + nameLength;
  }
  return entries;
}

describe("zip", () => {
  it("computes the standard CRC-32", () => {
    expect(crc32(bytes("123456789"))).toBe(0xcbf43926);
  });

  it("writes a stored archive with a valid central directory", () => {
    const zip = storedZip([{ name: "a.csv", data: bytes("x\r\n") }, { name: "b.csv", data: bytes("yz") }], new Date(2026, 11, 13, 10, 0, 0));
    expect([...zip.slice(0, 4)]).toEqual([0x50, 0x4b, 0x03, 0x04]);
    const entries = readZip(zip);
    expect(entries.map((e) => e.name)).toEqual(["a.csv", "b.csv"]);
    for (const e of entries) expect(e.crc).toBe(crc32(e.data));
    expect(new TextDecoder().decode(entries[1]?.data)).toBe("yz");
  });
});

describe("csv", () => {
  it("emits tidy tables whose rows match their header", () => {
    const tables = csvTables(fullReport());
    expect(tables.map((t) => t.name)).toEqual(["summary.csv", "functions.csv", "hot_lines.csv", "heap_series.csv", "audit_findings.csv", "leaks.csv", "heap_sites.csv"]);
    for (const t of tables) for (const row of t.rows) expect(row).toHaveLength(t.header.length);
    const functions = tables.find((t) => t.name === "functions.csv");
    expect(functions?.header.slice(0, 3)).toEqual(["function", "file", "is_user"]);
  });

  it("keeps only user functions unless the full tables were asked for", () => {
    const userOnly = csvTables(fullReport([])).find((t) => t.name === "functions.csv");
    expect(userOnly?.rows.every((r) => r[2] === "true")).toBe(true);
    const all = csvTables(fullReport(["fullTables"])).find((t) => t.name === "functions.csv");
    expect(all?.rows.some((r) => r[2] === "false")).toBe(true);
  });

  it("leaves call and miss columns empty when they cannot be trusted", () => {
    const input = reportInput();
    if (input.profile) input.profile.result = profileResult({ call_graph_reliable: false, cache: null });
    const data = buildReport(input, { sections: new Set(["profile"]), appendices: new Set() }, META);
    const functions = csvTables(data).find((t) => t.name === "functions.csv");
    const header = functions?.header ?? [];
    const row = functions?.rows[0] ?? [];
    for (const column of ["calls", "inclusive_ir", "ir_per_call", "self_i1mr_simulated", "self_dlmw_simulated"]) expect(row[header.indexOf(column)]).toBeNull();
  });

  it("writes RFC 4180 with CRLF and neutralised formulas", () => {
    const tables = csvTables(hostileReport());
    const findings = tables.find((t) => t.name === "audit_findings.csv");
    const text = findings ? tableCsv(findings) : "";
    expect(text.endsWith("\r\n")).toBe(true);
    expect(text.split("\r\n")[0]).toBe("kind,label,file,line,function,occurrences,bytes_leaked,what");
    expect(text).toContain('"</script>');
    const functions = tables.find((t) => t.name === "functions.csv");
    expect(tableCsv(functions ?? { name: "", header: [], rows: [] })).toContain("'=cmd|' /C calc'!A0");
  });

  it("lists the allocation sites with raw byte and block counts", () => {
    const sites = csvTables(fullReport()).find((t) => t.name === "heap_sites.csv");
    expect(sites?.header).toEqual(["file", "line", "function", "allocs", "allocated_bytes", "freed_bytes", "freed_blocks", "in_use_at_exit_bytes", "in_use_at_exit_blocks", "callees"]);
    expect(sites?.rows).toEqual([["main.c", 4, "main", 2, 80, 40, 1, 40, 1, "malloc"]]);
  });

  it("packs every table into one archive", () => {
    const entries = readZip(renderCsvZip(fullReport()));
    expect(entries.map((e) => e.name)).toContain("heap_series.csv");
    const heap = new TextDecoder().decode(entries.find((e) => e.name === "heap_series.csv")?.data);
    expect(heap.split("\r\n")[0]).toBe("step,line,live_bytes,leaked_bytes");
  });
});

describe("csv labelling", () => {
  it("names simulated miss figures as simulated and keeps the compile flags unguarded", () => {
    const tables = csvTables(fullReport(["fullTables"]));
    const functions = tables.find((t) => t.name === "functions.csv");
    expect(functions?.header).toContain("self_i1mr_simulated");
    expect(functions?.header).not.toContain("self_i1mr");
    const summary = tables.find((t) => t.name === "summary.csv");
    expect(summary?.rows.find((r) => r[1] === "i1mr")?.[0]).toBe("cache_simulated");
    const flags = summary?.rows.find((r) => r[1] === "compile_flags");
    expect(tableCsv({ name: "", header: ["section", "metric", "value", "unit"], rows: [flags ?? []] })).toContain("\r\nsource,compile_flags,gcc -g3 ");
  });
});
