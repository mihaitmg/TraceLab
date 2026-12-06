import { afterEach, describe, expect, it, vi } from "vitest";
import { traceStore } from "../../session/traceStore";
import { runCurrentProgram } from "./runProgram";

vi.mock("../../lib/demoMode", () => ({ IS_DEMO_MODE: true, REPOSITORY_URL: "https://example.test/TraceLab" }));

const realRun = traceStore.getState().run;

afterEach(() => {
  traceStore.setState({ run: realRun });
});

describe("runCurrentProgram in the static demo", () => {
  it("runCurrentProgram is a no-op in demo mode", () => {
    const run = vi.fn();
    traceStore.setState({ run });

    runCurrentProgram();

    expect(run).not.toHaveBeenCalled();
    expect(traceStore.getState().status).toBe("idle");
  });
});
