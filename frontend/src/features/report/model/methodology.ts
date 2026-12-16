/**
 * Reproducibility facts a report states that the wire does not carry. Each is a single
 * constant kept honest by a test against its source of truth (the backend settings, the
 * frontend package).
 */
import { sha256 } from "./sha256";

/** The flags the backend compiles every program with (`Settings.gcc_flags`). */
export const COMPILE_FLAGS: readonly string[] = ["-g3", "-O0", "-fno-inline", "-fno-omit-frame-pointer", "-no-pie", "-Wall"];

/** The TraceLab version, from `frontend/package.json` at build time. */
export const TRACELAB_VERSION: string = __TRACELAB_VERSION__;

/**
 * SHA-256 of `text` (UTF-8) as lowercase hex: through Web Crypto where the page has it,
 * otherwise (plain HTTP on any host but localhost) through the bundled implementation.
 */
export async function sha256Hex(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  // Both are typed as always present; outside a secure context `subtle` is not.
  const subtle = (globalThis.crypto as Crypto | undefined)?.subtle;
  const digest = subtle ? new Uint8Array(await subtle.digest("SHA-256", bytes)) : sha256(bytes);
  return [...digest].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}
