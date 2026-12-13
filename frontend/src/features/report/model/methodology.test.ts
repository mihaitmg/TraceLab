// @vitest-environment node
/// <reference types="node" />
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { COMPILE_FLAGS, sha256Hex, TRACELAB_VERSION } from "./methodology";

describe("methodology", () => {
  it("hashes the source with SHA-256 as lowercase hex", async () => {
    await expect(sha256Hex("abc")).resolves.toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  });

  it("states the compiler flags the backend actually uses", () => {
    const config = readFileSync(new URL("../../../../../backend/src/tracelab/config.py", import.meta.url), "utf8");
    const tuple = /gcc_flags: tuple\[str, \.\.\.\] = \(([^)]*)\)/.exec(config)?.[1] ?? "";
    const flags = [...tuple.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
    expect(flags.length).toBeGreaterThan(0);
    expect([...COMPILE_FLAGS]).toEqual(flags);
  });

  it("states the frontend package version", () => {
    const pkg = JSON.parse(readFileSync(new URL("../../../../package.json", import.meta.url), "utf8")) as { version: string };
    expect(TRACELAB_VERSION).toBe(pkg.version);
  });
});
