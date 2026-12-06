import { describe, expect, it } from "vitest";
import { isDemoMode, repositoryUrl } from "./demoMode";

describe("demo mode flag", () => {
  it("is on only for the exact string true", () => {
    expect(isDemoMode({ VITE_DEMO_MODE: "true" })).toBe(true);
    for (const value of [undefined, "", "false", "1", "TRUE", " true"]) {
      expect(isDemoMode(value === undefined ? {} : { VITE_DEMO_MODE: value }), String(value)).toBe(false);
    }
  });

  it("links the upstream repository by default", () => {
    expect(repositoryUrl({})).toBe("https://github.com/mihaitmg/TraceLab");
    expect(repositoryUrl({ VITE_REPOSITORY_URL: "   " })).toBe("https://github.com/mihaitmg/TraceLab");
  });

  it("links a fork when the build names one", () => {
    expect(repositoryUrl({ VITE_REPOSITORY_URL: " https://github.com/fork/TraceLab " })).toBe("https://github.com/fork/TraceLab");
  });
});
