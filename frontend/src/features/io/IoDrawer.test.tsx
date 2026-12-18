import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { traceStore } from "../../session/traceStore";
import { completed } from "../../test/builders";
import { IoDrawer } from "./IoDrawer";

afterEach(() => {
  act(() => {
    traceStore.getState().reset();
  });
});

describe("IoDrawer", () => {
  it("shows the exit status and output of a run that recorded no frame", () => {
    act(() => {
      traceStore.setState({ status: "completed", frames: [], cursor: 0, completion: completed(0, { exit_code: 3, stdout_delta: "hello\n" }) });
    });
    render(<IoDrawer />);
    expect(screen.getByText("exit code 3")).toBeInTheDocument();
    expect(screen.getByText("hello")).toBeInTheDocument();
  });
});
