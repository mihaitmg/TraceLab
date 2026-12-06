import { act } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { traceStore } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { runCurrentProgram } from "./runProgram";

const realRun = traceStore.getState().run;

afterEach(() => {
  act(() => {
    traceStore.setState({ run: realRun });
    traceStore.getState().reset();
  });
});

describe("runCurrentProgram", () => {
  it("traces the editor's code with its stdin", () => {
    const run = vi.fn();
    traceStore.setState({ run });
    workspaceStore.setState({ code: "int main(void) { return 0; }", stdin: "5\n" });

    runCurrentProgram();

    expect(run).toHaveBeenCalledWith("int main(void) { return 0; }", "5\n");
  });
});
