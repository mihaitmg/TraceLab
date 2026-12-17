/**
 * The memory audit as SARIF 2.1.0, for code-scanning dashboards and IDEs: one rule per
 * Memcheck kind, one result per record, located at its user line with the whole stack.
 */
import type { ValgrindFrame } from "../../../api/contracts";
import { REPOSITORY_URL } from "../../../lib/demoMode";
import { type FileMapper, singleSourceMapper } from "../../../session/sourceFiles";
import type { Finding } from "../model/auditAnalytics";
import type { ReportData } from "../model/buildReport";

export const SARIF_SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json";
const SRCROOT = "SRCROOT";

type Level = "error" | "warning" | "note";

export function sarifLevel(kind: string): Level {
  if (!kind.startsWith("Leak_") || kind === "Leak_DefinitelyLost") return "error";
  return kind === "Leak_StillReachable" ? "note" : "warning";
}

/** A relative URI reference under SRCROOT (no leading `/`), each segment percent-encoded. */
function uriOf(name: string): string {
  return name.replace(/^(?:\.?\/)+/, "").split("/").map(encodeURIComponent).join("/");
}

function physical(uri: string, line: number) {
  return { artifactLocation: { uri, uriBaseId: SRCROOT }, region: { startLine: line } };
}

function stackFrame(frame: ValgrindFrame, toUri: (file: string) => string) {
  const location: Record<string, unknown> = { logicalLocations: [{ name: frame.fn || "???", kind: "function" }] };
  if (frame.is_user_code && frame.line > 0) location.physicalLocation = physical(toUri(frame.file), frame.line);
  else if (frame.file) location.message = { text: `${frame.file}${frame.line > 0 ? `:${String(frame.line)}` : ""}` };
  return { location, properties: { ip: frame.ip } };
}

/** Where the block was allocated or freed (Memcheck's auxiliary stacks), at their user lines. */
function relatedLocations(finding: Finding, toUri: (file: string) => string) {
  return finding.aux.flatMap((aux, id) => {
    const user = aux.stack.find((f) => f.is_user_code && f.line > 0);
    return user ? [{ id, message: { text: aux.text }, physicalLocation: physical(toUri(user.file), user.line) }] : [];
  });
}

function result(finding: Finding, ruleIndex: number, toUri: (file: string) => string) {
  const related = relatedLocations(finding, toUri);
  return {
    ruleId: finding.kind,
    ruleIndex,
    level: sarifLevel(finding.kind),
    message: { text: finding.what },
    ...(finding.line > 0 ? { locations: [{ physicalLocation: physical(toUri(finding.file), finding.line) }] } : {}),
    stacks: [{ message: { text: "Memcheck stack" }, frames: finding.stack.map((f) => stackFrame(f, toUri)) }],
    ...(related.length > 0 ? { relatedLocations: related } : {}),
    properties: { occurrences: finding.occurrences, bytesLeaked: finding.bytesLeaked, function: finding.function },
  };
}

/** `toBuffer`: the seam from a recorded file to its editor buffer (one buffer today). */
export function renderSarif(data: ReportData, toBuffer: FileMapper = singleSourceMapper(data.meta.sourceName)): string {
  const audit = data.audit;
  if (!audit) throw new Error("SARIF needs the memory audit section");
  const toUri = (file: string) => uriOf(toBuffer(file));
  const uri = uriOf(data.meta.sourceName);
  const rules: { id: string; name: string; shortDescription: { text: string }; defaultConfiguration: { level: Level } }[] = [];
  const index = new Map<string, number>();
  for (const f of audit.findings) {
    if (index.has(f.kind)) continue;
    index.set(f.kind, rules.length);
    rules.push({ id: f.kind, name: f.kind, shortDescription: { text: f.label }, defaultConfiguration: { level: sarifLevel(f.kind) } });
  }
  const sarif = {
    $schema: SARIF_SCHEMA,
    version: "2.1.0",
    runs: [
      {
        tool: { driver: { name: "TraceLab Memcheck", version: data.meta.tracelabVersion, informationUri: REPOSITORY_URL, rules } },
        originalUriBaseIds: { [SRCROOT]: { description: { text: "The directory holding the audited source file." } } },
        artifacts: [{ location: { uri, uriBaseId: SRCROOT }, hashes: { "sha-256": data.meta.sourceSha256 } }],
        results: audit.findings.map((f) => result(f, index.get(f.kind) ?? 0, toUri)),
        invocations: [
          {
            executionSuccessful: audit.status === "completed" && audit.partial === null,
            ...(audit.partial === null ? {} : { toolExecutionNotifications: [{ level: "warning", message: { text: audit.partial } }] }),
            properties: { exit: audit.exit, compileFlags: data.meta.compileFlags },
          },
        ],
        properties: { generatedAt: data.meta.generatedAt, partial: audit.partial },
      },
    ],
  };
  return `${JSON.stringify(sarif, null, 2)}\n`;
}
