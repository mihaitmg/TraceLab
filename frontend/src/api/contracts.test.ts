import { describe, expect, it } from "vitest";
import { snapshot } from "../test/builders";
import {
  isCompoundElement,
  isTerminalEvent,
  parseTraceEvent,
  ProtocolError,
  SCHEMA_MISMATCH,
  SCHEMA_VERSION,
  SchemaMismatchError,
  schemaMismatchMessage,
} from "./contracts";

describe("parseTraceEvent", () => {
  it("accepts every server event kind", () => {
    expect(parseTraceEvent(JSON.stringify(snapshot(0))).event).toBe("snapshot");
    expect(parseTraceEvent('{"event":"completed","total_steps":1,"exit_code":0,"signal":null,"stdout_delta":null}').event).toBe("completed");
    expect(parseTraceEvent('{"event":"error","error_type":"X","detail":"d"}').event).toBe("error");
    expect(parseTraceEvent('{"event":"compile_error","stderr":"boom"}').event).toBe("compile_error");
  });

  it("rejects malformed frames", () => {
    expect(() => parseTraceEvent("not json")).toThrow(ProtocolError);
    expect(() => parseTraceEvent("[1,2]")).toThrow(ProtocolError);
    expect(() => parseTraceEvent('{"event":"mystery"}')).toThrow(/Unknown trace event kind/);
  });

  it("parseTraceEvent rejects live v4 and v5 snapshots", () => {
    expect(() => parseTraceEvent(JSON.stringify({ ...snapshot(0), schema_version: 4 }))).toThrow(SchemaMismatchError);
    expect(() => parseTraceEvent(JSON.stringify({ ...snapshot(0), schema_version: 5 }))).toThrow(SchemaMismatchError);
  });

  it("rejects snapshots from another schema version as a SchemaMismatch", () => {
    const parse = () => parseTraceEvent(JSON.stringify({ ...snapshot(0), schema_version: 3 }));
    expect(parse).toThrow(SchemaMismatchError);
    expect(parse).toThrow(ProtocolError);
    expect(parse).toThrow("Backend wire schema v3 does not match frontend v6 — restart the backend server");
  });

  it("tells a stale tab apart from a stale backend", () => {
    expect(() => parseTraceEvent(JSON.stringify({ ...snapshot(0), schema_version: 7 }))).toThrow(
      "Backend wire schema v7 does not match frontend v6 — reload the page to load the matching frontend",
    );
  });

  it("names an unversioned snapshot without crashing", () => {
    const unversioned: Record<string, unknown> = { ...snapshot(0) };
    delete unversioned.schema_version;
    let error: unknown = null;
    try {
      parseTraceEvent(JSON.stringify(unversioned));
    } catch (err) {
      error = err;
    }
    expect(error).toBeInstanceOf(SchemaMismatchError);
    expect((error as SchemaMismatchError).received).toBeUndefined();
    expect((error as SchemaMismatchError).name).toBe(SCHEMA_MISMATCH);
    expect((error as SchemaMismatchError).message).toBe("Backend wire schema v? does not match frontend v6 — restart the backend server");
  });

  it("checks the version of snapshots only", () => {
    expect(parseTraceEvent('{"event":"completed","total_steps":1,"exit_code":0,"signal":null,"stdout_delta":null}').event).toBe("completed");
  });
});

describe("schemaMismatchMessage", () => {
  it("formats the received version against the frontend's", () => {
    expect(SCHEMA_VERSION).toBe(6);
    expect(schemaMismatchMessage(3)).toBe("Backend wire schema v3 does not match frontend v6 — restart the backend server");
  });
});

describe("guards", () => {
  it("classifies terminal events", () => {
    expect(isTerminalEvent(snapshot(0))).toBe(false);
    expect(isTerminalEvent({ event: "compile_error", stderr: "" })).toBe(true);
  });

  it("distinguishes compound array elements from scalars", () => {
    expect(isCompoundElement(3)).toBe(false);
    expect(isCompoundElement("∞")).toBe(false);
    expect(isCompoundElement({ fields: { a: 1 }, label: "a", value: 1, secondary: "", address: null })).toBe(true);
  });

  it("never takes a null element (from an untrusted recording) for a compound one", () => {
    expect(isCompoundElement(null)).toBe(false);
  });
});
