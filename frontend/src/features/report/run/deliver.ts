/**
 * Hand a rendered report to the user: a download, or the browser's print dialog for
 * PDF. Printing goes through a hidden iframe holding the report as `srcdoc`, sandboxed
 * without scripts (only `allow-modals`, which print needs, and `allow-same-origin`, so
 * this page may call its `print()`); no `window.open`, so no popup blocker after an await.
 */
import { downloadBlob } from "../../../lib/download";
import type { ExportFormat } from "../model/reportTypes";
import type { ReportFile } from "../format";

export const PRINT_SANDBOX = "allow-same-origin allow-modals";
/** The frame is removed on `afterprint`, or after this long if the browser never says. */
export const PRINT_CLEANUP_MS = 60_000;
/** A frame that has not loaded by then is given up on (removed, and the print rejected). */
export const PRINT_LOAD_TIMEOUT_MS = 30_000;

export function printHtml(html: string, doc: Document = document): Promise<void> {
  return new Promise((resolve, reject) => {
    const iframe = doc.createElement("iframe");
    iframe.setAttribute("sandbox", PRINT_SANDBOX);
    iframe.setAttribute("aria-hidden", "true");
    iframe.title = "Report print preview";
    iframe.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;opacity:0;pointer-events:none";
    iframe.srcdoc = html;
    let settled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const cleanup = () => {
      if (timer !== null) clearTimeout(timer);
      timer = null;
      iframe.remove();
    };
    const fail = (error: Error) => {
      settled = true;
      cleanup();
      reject(error);
    };
    iframe.addEventListener(
      "load",
      () => {
        if (settled) return;
        settled = true;
        if (timer !== null) clearTimeout(timer);
        const view = iframe.contentWindow;
        if (!view) {
          fail(new Error("The print frame did not load."));
          return;
        }
        view.addEventListener("afterprint", cleanup, { once: true });
        timer = setTimeout(cleanup, PRINT_CLEANUP_MS);
        try {
          view.focus();
          view.print();
          resolve();
        } catch (error) {
          fail(error instanceof Error ? error : new Error(String(error)));
        }
      },
      { once: true },
    );
    // Armed before the frame is attached, so a `load` that never comes cannot leak it.
    timer = setTimeout(() => {
      if (!settled) fail(new Error("The print frame did not load."));
    }, PRINT_LOAD_TIMEOUT_MS);
    doc.body.append(iframe);
  });
}

export async function deliver(format: ExportFormat, file: ReportFile, doc: Document = document): Promise<void> {
  if (format === "pdf") {
    await printHtml(typeof file.body === "string" ? file.body : new TextDecoder().decode(file.body), doc);
    return;
  }
  downloadBlob(file.name, new Blob([file.body], { type: file.mime }), doc);
}
