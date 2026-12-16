import { afterEach, describe, expect, it, vi } from "vitest";
import { downloadBlob } from "../../../lib/download";
import { deliver, PRINT_LOAD_TIMEOUT_MS, PRINT_SANDBOX, printHtml } from "./deliver";

function stubObjectUrls() {
  const created: Blob[] = [];
  Object.defineProperty(URL, "createObjectURL", { value: vi.fn((blob: Blob) => (created.push(blob), "blob:x")), configurable: true });
  Object.defineProperty(URL, "revokeObjectURL", { value: vi.fn(), configurable: true });
  return created;
}

afterEach(() => {
  Reflect.deleteProperty(URL, "createObjectURL");
  Reflect.deleteProperty(URL, "revokeObjectURL");
  vi.restoreAllMocks();
  vi.useRealTimers();
  document.body.innerHTML = "";
});

describe("downloadBlob", () => {
  it("saves a blob under its name through a detached anchor", () => {
    stubObjectUrls();
    const clicks: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicks.push(this.download);
    });
    downloadBlob("r.md", new Blob(["x"]));
    expect(clicks).toEqual(["r.md"]);
    expect(document.querySelector("a")).toBeNull();
  });
});

describe("printHtml", () => {
  function frame(): HTMLIFrameElement {
    const iframe = document.querySelector("iframe");
    if (!iframe) throw new Error("no print frame");
    return iframe;
  }

  /** jsdom has no printing: every frame gets this window (jsdom may fire `load` on append). */
  function fakeFrameWindow() {
    const view = Object.assign(new EventTarget(), { print: vi.fn(), focus: vi.fn() });
    vi.spyOn(HTMLIFrameElement.prototype, "contentWindow", "get").mockReturnValue(view as unknown as Window);
    return view;
  }

  it("prints the document from a hidden sandboxed frame without scripts", async () => {
    const view = fakeFrameWindow();
    const done = printHtml("<!DOCTYPE html><p>report</p>");
    const iframe = frame();
    expect(iframe.getAttribute("sandbox")).toBe(PRINT_SANDBOX);
    expect(PRINT_SANDBOX.split(" ").sort()).toEqual(["allow-modals", "allow-same-origin"]);
    expect(iframe.getAttribute("srcdoc")).toBe("<!DOCTYPE html><p>report</p>");
    iframe.dispatchEvent(new Event("load"));
    await done;
    expect(view.print).toHaveBeenCalledOnce();
    view.dispatchEvent(new Event("afterprint"));
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("removes the frame after a minute when no afterprint arrives", async () => {
    vi.useFakeTimers();
    fakeFrameWindow();
    const done = printHtml("<p>x</p>");
    frame().dispatchEvent(new Event("load"));
    await done;
    vi.advanceTimersByTime(60_000);
    expect(document.querySelector("iframe")).toBeNull();
  });
});

describe("printHtml when the frame never loads", () => {
  /** Holds back the frame's `load` listener (its only one), so it never runs; returns a way to run it late. */
  function withholdLoad() {
    const held: EventListener[] = [];
    vi.spyOn(HTMLIFrameElement.prototype, "addEventListener").mockImplementation((type: string, listener: EventListenerOrEventListenerObject | null) => {
      if (type === "load" && typeof listener === "function") held.push(listener);
    });
    return () => {
      for (const listener of held) listener(new Event("load"));
    };
  }

  it("rejects and removes the frame once the load timeout passes", async () => {
    vi.useFakeTimers();
    withholdLoad();
    const view = Object.assign(new EventTarget(), { print: vi.fn(), focus: vi.fn() });
    vi.spyOn(HTMLIFrameElement.prototype, "contentWindow", "get").mockReturnValue(view as unknown as Window);
    const done = printHtml("<p>x</p>");
    const outcome = expect(done).rejects.toThrow(/did not load/);
    expect(document.querySelector("iframe")).not.toBeNull();
    vi.advanceTimersByTime(PRINT_LOAD_TIMEOUT_MS);
    await outcome;
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("does not print when the frame loads after giving up", async () => {
    vi.useFakeTimers();
    const loadLate = withholdLoad();
    const view = Object.assign(new EventTarget(), { print: vi.fn(), focus: vi.fn() });
    vi.spyOn(HTMLIFrameElement.prototype, "contentWindow", "get").mockReturnValue(view as unknown as Window);
    const done = printHtml("<p>x</p>");
    const outcome = expect(done).rejects.toThrow();
    vi.advanceTimersByTime(PRINT_LOAD_TIMEOUT_MS);
    await outcome;
    loadLate();
    expect(view.print).not.toHaveBeenCalled();
  });
});

describe("deliver", () => {
  it("downloads every format but PDF", async () => {
    const created = stubObjectUrls();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    await deliver("markdown", { name: "r.md", mime: "text/markdown", body: "# r" });
    expect(created[0]?.type).toBe("text/markdown");
    expect(document.querySelector("iframe")).toBeNull();
  });
});
