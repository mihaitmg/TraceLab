// @vitest-environment node
/// <reference types="node" />
import { createHash } from "node:crypto";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sha256Hex } from "./methodology";
import { sha256 } from "./sha256";

const hex = (bytes: Uint8Array) => [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
const utf8 = (text: string) => new TextEncoder().encode(text);

describe("sha256 (pure)", () => {
  // FIPS 180-4 / NIST CAVP example messages.
  it.each([
    ["", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
    ["abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"],
    ["abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq", "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"],
  ])("hashes %j", (text, digest) => {
    expect(hex(sha256(utf8(text)))).toBe(digest);
  });

  it("hashes a million 'a's", () => {
    expect(hex(sha256(new Uint8Array(1_000_000).fill(0x61)))).toBe("cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0");
  });

  it("matches the platform hash around every block-padding boundary and for multi-byte UTF-8", () => {
    for (let n = 0; n <= 130; n++) {
      const bytes = utf8("x".repeat(n));
      expect(hex(sha256(bytes)), `length ${String(n)}`).toBe(createHash("sha256").update(bytes).digest("hex"));
    }
    const text = "int main(void) { puts(\"ăîșț — 漢字 🙂\"); }\n";
    expect(hex(sha256(utf8(text)))).toBe(createHash("sha256").update(text, "utf8").digest("hex"));
  });
});

describe("sha256Hex outside a secure context", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("falls back to the pure implementation when Web Crypto has no subtle", async () => {
    vi.stubGlobal("crypto", {});
    await expect(sha256Hex("abc")).resolves.toBe("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  });

  it("falls back when there is no crypto at all", async () => {
    vi.stubGlobal("crypto", undefined);
    await expect(sha256Hex("ăîșț")).resolves.toBe(createHash("sha256").update("ăîșț", "utf8").digest("hex"));
  });
});
