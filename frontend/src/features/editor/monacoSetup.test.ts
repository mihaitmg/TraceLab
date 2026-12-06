import { loader } from "@monaco-editor/react";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import * as bundled from "monaco-editor/editor/editor.api";
import { EDITOR_THEME, setupMonaco } from "./monacoSetup";

describe("Monaco setup", () => {
  beforeAll(() => {
    // jsdom has no matchMedia; Monaco's theme service queries it when a theme is defined.
    const query = (media: string): Partial<MediaQueryList> => ({ matches: false, media, addEventListener: () => undefined, removeEventListener: () => undefined });
    vi.stubGlobal("matchMedia", query);
  });

  afterAll(() => {
    vi.unstubAllGlobals();
  });

  it("hands the locally bundled Monaco to the React loader, so nothing is fetched from a CDN", async () => {
    const before = document.querySelectorAll("script").length;
    const configured = setupMonaco();
    expect(configured).toBe(bundled);
    const instance: unknown = await loader.init();
    expect(instance).toBe(bundled);
    // The loader injects a <script src=".../vs/loader.js"> only when it has to download Monaco.
    expect(document.querySelectorAll("script")).toHaveLength(before);
    expect([...document.querySelectorAll("script")].some((s) => /cdn|jsdelivr|unpkg/.test(s.src))).toBe(false);
    expect(EDITOR_THEME).toBe("tracelab-dark");
  });

  it("is idempotent", () => {
    expect(setupMonaco()).toBe(setupMonaco());
  });

  it("registers the suggest, parameter-hints and snippet contributions", () => {
    const monaco = setupMonaco();
    const host = document.createElement("div");
    document.body.append(host);
    const editor = monaco.editor.create(host, { value: "int x;", language: "c" });
    try {
      for (const id of ["editor.contrib.suggestController", "editor.controller.parameterHints", "snippetController2"]) {
        expect(editor.getContribution(id), id).not.toBeNull();
      }
    } finally {
      editor.dispose();
      host.remove();
    }
  });
});
