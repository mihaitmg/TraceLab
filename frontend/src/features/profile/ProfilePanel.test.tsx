import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { editorStore } from "../../session/editorStore";
import { profileStore } from "../../session/profileStore";
import { workspaceStore } from "../../session/workspaceStore";
import { type ProfileFixture, profileResponse } from "../../test/profileFixtures";
import { ProfilePanel } from "./ProfilePanel";

const CODE = "int main(void) { return 0; }\n";
const actions = { run: profileStore.getState().run, cancel: profileStore.getState().cancel };

function showProfile(name: ProfileFixture, simulateCache = false) {
  profileStore.setState({ status: "done", result: profileResponse(name), source: { code: CODE, stdin: "", simulateCache }, failure: null, durationMs: 1500 });
}

function firstColumn(table: HTMLElement): string[] {
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) => row.querySelector("td")?.textContent ?? "");
}

beforeEach(() => {
  workspaceStore.setState({ code: CODE, stdin: "" });
  profileStore.getState().clear();
});

afterEach(() => {
  profileStore.setState(actions);
  profileStore.getState().clear();
});

describe("ProfilePanel", () => {
  it("runs a profile with the Simulate cache choice", () => {
    const run = vi.fn();
    profileStore.setState({ run });
    render(<ProfilePanel />);
    expect(screen.getByText("No CPU profile yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run profile" }));
    expect(run).toHaveBeenLastCalledWith(CODE, "", false);
    fireEvent.click(screen.getByRole("checkbox", { name: "Simulate cache" }));
    expect(screen.getByTestId("cache-geometry")).toHaveTextContent("Simulated cache, not your CPU");
    fireEvent.click(screen.getByRole("button", { name: "Run profile" }));
    expect(run).toHaveBeenLastCalledWith(CODE, "", true);
  });

  it("shows progress and lets the user cancel", () => {
    const cancel = vi.fn();
    profileStore.setState({ status: "running", cancel });
    render(<ProfilePanel />);
    expect(screen.getByRole("status")).toHaveTextContent("Running the program under Valgrind Callgrind");
    fireEvent.click(screen.getByRole("button", { name: "Cancel profile" }));
    expect(cancel).toHaveBeenCalled();
  });

  it("summarizes instructions and the hot function, without cache figures for an Ir-only run", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const summary = screen.getByRole("region", { name: "Profile summary" });
    expect(summary).toHaveTextContent("Instructions (Ir)376,426");
    expect(within(summary).getByRole("button", { name: "fib" })).toBeInTheDocument();
    expect(screen.queryByText(/Simulated/)).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Simulated L1 misses/ })).not.toBeInTheDocument();
  });

  it("shows simulated miss rates and the reported geometry for a cache run", () => {
    showProfile("cache", true);
    render(<ProfilePanel />);
    const summary = screen.getByRole("region", { name: "Profile summary" });
    expect(summary).toHaveTextContent("Simulated L1 miss rate");
    expect(summary).toHaveTextContent("Simulated LL miss rate");
    expect(screen.getByTestId("cache-geometry")).toHaveTextContent("Simulated cache, not your CPU: I1 32 KiB 8-way · D1 32 KiB 8-way · LL 8 MiB 16-way · 64 B lines");
    expect(within(screen.getByRole("table", { name: "Functions" })).getByRole("columnheader", { name: /Simulated L1 misses/ })).toBeInTheDocument();
  });

  it("sorts the functions table by a header and flips the order on a second click", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const table = screen.getByRole("table", { name: "Functions" });
    const header = within(table).getByRole("button", { name: "Function" });
    fireEvent.click(header);
    const ascending = firstColumn(table);
    expect(ascending).toEqual([...ascending].sort((a, b) => a.localeCompare(b)));
    expect(within(table).getByRole("columnheader", { name: /Function/ })).toHaveAttribute("aria-sort", "ascending");
    fireEvent.click(header);
    expect(firstColumn(table)).toEqual([...ascending].reverse());
  });

  it("jumps to the editor from a function and from a hot line", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const before = editorStore.getState().reveal?.nonce ?? 0;
    fireEvent.click(within(screen.getByRole("table", { name: "Functions" })).getByRole("button", { name: "fib" }));
    expect(editorStore.getState().reveal).toMatchObject({ line: 6, nonce: before + 1 });
    const hot = within(screen.getByRole("table", { name: "Hot lines" })).getAllByRole("button", { name: /^\d+$/ })[0]!;
    fireEvent.click(hot);
    expect(editorStore.getState().reveal?.line).toBe(Number(hot.textContent));
    expect(within(screen.getByRole("table", { name: "Functions" })).queryByRole("button", { name: "printf" })).not.toBeInTheDocument();
  });

  it("marks a profile outdated once the source changes", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    expect(screen.queryByText("outdated: source changed")).not.toBeInTheDocument();
    act(() => {
      workspaceStore.setState({ code: `${CODE}// edited\n` });
    });
    expect(screen.getByText("outdated: source changed")).toBeInTheDocument();
  });

  it("labels a timed-out profile partial and still shows its costs", () => {
    showProfile("timeout");
    render(<ProfilePanel />);
    expect(screen.getByText("partial profile")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Partial profile" })).toHaveTextContent("Callgrind exceeded 1s and was stopped");
    expect(within(screen.getByRole("table", { name: "Functions" })).getByRole("button", { name: "spin" })).toBeInTheDocument();
  });

  it("hides calls and inclusive costs when the call graph is unreliable (arm64)", () => {
    showProfile("recursion");
    profileStore.setState({ result: { ...profileResponse("recursion"), call_graph_reliable: false } });
    render(<ProfilePanel />);
    expect(screen.getByRole("region", { name: "Call graph unavailable" })).toHaveTextContent("call counts and inclusive costs are hidden");
    for (const name of ["Functions", "Hot lines"]) {
      const table = screen.getByRole("table", { name });
      expect(within(table).queryByRole("columnheader", { name: /Calls/ })).not.toBeInTheDocument();
      expect(within(table).queryByRole("columnheader", { name: /Inclusive/ })).not.toBeInTheDocument();
      expect(within(table).getByRole("columnheader", { name: /Self/ })).toBeInTheDocument();
    }
    expect(screen.getByRole("region", { name: "Profile summary" })).toHaveTextContent("Instructions (Ir)376,426");
  });

  it("keeps calls and inclusive costs on a reliable call graph", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    expect(screen.queryByRole("region", { name: "Call graph unavailable" })).not.toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Functions" });
    expect(within(table).getByRole("columnheader", { name: /Calls/ })).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: /Inclusive/ })).toBeInTheDocument();
  });

  it("shows the reason when Callgrind runs out of memory", () => {
    profileStore.setState({
      status: "done",
      result: { ...profileResponse("compile_error"), status: "error", compile_error: null, call_graph_reliable: false, detail: "Callgrind ran out of memory and stopped before writing a profile." },
      source: { code: CODE, stdin: "", simulateCache: false },
      failure: null,
      durationMs: 900,
    });
    render(<ProfilePanel />);
    expect(screen.getByRole("alert")).toHaveTextContent("Callgrind ran out of memory");
    expect(screen.queryByRole("region", { name: "Call graph unavailable" })).not.toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "Functions" })).not.toBeInTheDocument();
  });

  it("shows compile errors and request failures", () => {
    showProfile("compile_error");
    render(<ProfilePanel />);
    expect(screen.getByText(/‘x’ undeclared/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Profile summary" })).not.toBeInTheDocument();
    act(() => {
      profileStore.setState({ status: "failed", failure: { kind: "busy", title: "Server busy", detail: "Try again in a moment." } });
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Server busy");
  });
});
