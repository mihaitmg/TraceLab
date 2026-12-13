/** Save a blob as a file through a temporary anchor (recordings, exported reports). */

/** How long the download's object URL outlives the click (a revoked URL can abort it). */
const REVOKE_DELAY_MS = 30_000;

export function downloadBlob(name: string, blob: Blob, doc: Document = document): void {
  const url = URL.createObjectURL(blob);
  const anchor = doc.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.hidden = true;
  doc.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, REVOKE_DELAY_MS);
}
