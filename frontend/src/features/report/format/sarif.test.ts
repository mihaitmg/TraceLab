import { describe, expect, it } from "vitest";
import { buildReport } from "../model/buildReport";
import { auditResult, diagnostic, frameOf } from "../testing/fixtures";
import { fullReport, META, reportInput } from "../testing/reports";
import { renderSarif, SARIF_SCHEMA } from "./sarif";

interface Sarif {
  $schema: string;
  version: string;
  runs: {
    tool: { driver: { name: string; rules: { id: string }[] } };
    results: {
      ruleId: string;
      level: string;
      locations?: { physicalLocation: { artifactLocation: { uri: string; uriBaseId: string }; region: { startLine: number } } }[];
      stacks: { frames: unknown[] }[];
      properties: { occurrences: number };
    }[];
  }[];
}

describe("renderSarif", () => {
  const input = reportInput();
  if (input.audit) {
    input.audit.result = auditResult({
      errors: [
        diagnostic({ kind: "InvalidRead", line: 7, occurrences: 2 }),
        diagnostic({ id: "2", kind: "InvalidRead", line: 8 }),
        diagnostic({ id: "3", kind: "Leak_StillReachable", what: "8 bytes still reachable", bytes_leaked: 8, line: 6, stack: [frameOf("malloc", 0, false), frameOf("main", 6)] }),
        diagnostic({ id: "4", kind: "Leak_PossiblyLost", line: 0, file: "", function: "", stack: [frameOf("calloc", 0, false)] }),
      ],
    });
  }
  const sarif = JSON.parse(renderSarif(buildReport(input, { sections: new Set(["audit"]), appendices: new Set() }, META))) as Sarif;
  const run = sarif.runs[0];

  it("is SARIF 2.1.0 from the TraceLab Memcheck driver", () => {
    expect(sarif.version).toBe("2.1.0");
    expect(sarif.$schema).toBe(SARIF_SCHEMA);
    expect(run?.tool.driver.name).toBe("TraceLab Memcheck");
    const ids = run?.tool.driver.rules.map((r) => r.id) ?? [];
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toEqual(["InvalidRead", "Leak_StillReachable", "Leak_PossiblyLost"]);
  });

  it("maps severities and locations", () => {
    const [read, , reachable, possibly] = run?.results ?? [];
    expect(read?.level).toBe("error");
    expect(read?.locations?.[0]?.physicalLocation).toEqual({ artifactLocation: { uri: "main.c", uriBaseId: "SRCROOT" }, region: { startLine: 7 } });
    expect(read?.properties.occurrences).toBe(2);
    expect(reachable?.level).toBe("note");
    expect(reachable?.stacks[0]?.frames).toHaveLength(2);
    expect(possibly?.level).toBe("warning");
    expect(possibly?.locations).toBeUndefined();
  });

  it("reports a whole audit as a successful execution with no notifications", () => {
    const invocation = (run as unknown as { invocations: Record<string, unknown>[] }).invocations[0];
    expect(invocation?.executionSuccessful).toBe(true);
    expect(invocation?.toolExecutionNotifications).toBeUndefined();
  });

  it("reports an audit whose report was cut off as an unsuccessful execution and says why", () => {
    const cut = reportInput();
    if (cut.audit) cut.audit.result = auditResult({ detail: "The Memcheck report was cut off; only the diagnostics read are shown." });
    const out = JSON.parse(renderSarif(buildReport(cut, { sections: new Set(["audit"]), appendices: new Set() }, META))) as {
      runs: { invocations: { executionSuccessful: boolean; toolExecutionNotifications?: { level: string; message: { text: string } }[] }[]; properties: { partial: string | null } }[];
    };
    const invocation = out.runs[0]?.invocations[0];
    expect(invocation?.executionSuccessful).toBe(false);
    expect(invocation?.toolExecutionNotifications).toEqual([{ level: "warning", message: { text: "The Memcheck report was cut off; only the diagnostics read are shown." } }]);
    expect(out.runs[0]?.properties.partial).toBe("The Memcheck report was cut off; only the diagnostics read are shown.");
  });

  it("needs the memory audit", () => {
    expect(() => renderSarif(fullReport([], ["trace"]))).toThrow("SARIF needs the memory audit section");
  });
});

describe("renderSarif uris", () => {
  it("maps recorded files to the buffer through the file seam and keeps uris relative", () => {
    const data = fullReport([], ["audit"]);
    const sarif = JSON.parse(renderSarif({ ...data, meta: { ...data.meta, sourceName: "/abs/dir/x.c" } })) as Sarif;
    const uri = sarif.runs[0]?.results[0]?.locations?.[0]?.physicalLocation.artifactLocation.uri;
    expect(uri).toBe("abs/dir/x.c");
  });
});
