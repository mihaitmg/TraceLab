import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { editorStore } from "../../session/editorStore";
import { profileStore } from "../../session/profileStore";
import { PROFILE_VIEW_DEFAULTS, profileViewStore } from "../../session/profileViewStore";
import { workspaceStore } from "../../session/workspaceStore";
import { costs, functionCost, lineCost, type ProfileFixture, profileOf, profileResponse } from "../../test/profileFixtures";
import recursionSource from "../../../../backend/tests/fixtures/c/profile_recursion.c?raw";
import { ProfilePanel } from "./ProfilePanel";

const CODE = "int main(void) { return 0; }\n";
const actions = { run: profileStore.getState().run, cancel: profileStore.getState().cancel };

function showProfile(name: ProfileFixture, simulateCache = false, code = CODE) {
  workspaceStore.setState({ code });
  profileStore.setState({ status: "done", result: profileResponse(name), source: { code, stdin: "", simulateCache, bindNow: true }, failure: null, durationMs: 1500 });
}

function columnTexts(table: HTMLElement, header: RegExp): string[] {
  const headers = within(table).getAllByRole("columnheader");
  const index = headers.findIndex((th) => header.test(th.textContent));
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) => row.querySelectorAll("td")[index]?.textContent ?? "");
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
  profileViewStore.setState(PROFILE_VIEW_DEFAULTS);
});

afterEach(() => {
  profileStore.setState(actions);
  profileStore.getState().clear();
});

describe("ProfilePanel", () => {
  it("runs a profile with the Simulate cache and LD_BIND_NOW choices", () => {
    const run = vi.fn();
    profileStore.setState({ run });
    render(<ProfilePanel />);
    expect(screen.getByText("No CPU profile yet")).toBeInTheDocument();
    const bindNow = screen.getByRole("checkbox", { name: "Resolve symbols before main" });
    expect(bindNow).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Run profile" }));
    expect(run).toHaveBeenLastCalledWith(CODE, "", false, true);
    fireEvent.click(screen.getByRole("checkbox", { name: "Simulate cache" }));
    expect(screen.getByTestId("cache-geometry")).toHaveTextContent("Simulated cache, not your CPU");
    fireEvent.click(bindNow);
    fireEvent.click(screen.getByRole("button", { name: "Run profile" }));
    expect(run).toHaveBeenLastCalledWith(CODE, "", true, false);
  });

  it("explains every option in an info tip", () => {
    showProfile("cache", true);
    render(<ProfilePanel />);
    const tips = ["About Simulate cache", "About Resolve symbols before main", "About scope", "About min share", "About metric"];
    for (const name of tips) {
      const button = screen.getByRole("button", { name });
      expect(button).toHaveAttribute("aria-expanded", "false");
      fireEvent.click(button);
      expect(button).toHaveAttribute("aria-expanded", "true");
      expect(document.getElementById(button.getAttribute("aria-describedby")!)).toBeVisible();
      fireEvent.click(button);
      expect(button).toHaveAttribute("aria-expanded", "false");
    }
    fireEvent.click(screen.getByRole("button", { name: "About Simulate cache" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("I1 32 KiB 8-way · D1 32 KiB 8-way · LL 8 MiB 16-way · 64 B lines");
    fireEvent.click(screen.getByRole("button", { name: "About Simulate cache" }));
    fireEvent.click(screen.getByRole("button", { name: "About Resolve symbols before main" }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("LD_BIND_NOW=1");
  });

  it("does not mark the profile outdated when only a run option changes", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Simulate cache" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Resolve symbols before main" }));
    expect(screen.queryByText("outdated: source changed")).not.toBeInTheDocument();
  });

  it("scopes the functions table to your code, or everything with start-up frames last", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const table = screen.getByRole("table", { name: "Functions" });
    expect(firstColumn(table)).toEqual(["fib", "sum_to", "is_even", "is_odd", "main"]);
    const all = screen.getByRole("radio", { name: /^All \(\+\d+ library\)$/ });
    expect(screen.getByRole("radio", { name: "Your code (5)" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(all);
    expect(all).toHaveAttribute("aria-checked", "true");
    const names = firstColumn(table);
    expect(names).toContain("printf");
    expect(new Set(names.slice(-2).map((name) => name.replace("start-up", "")))).toEqual(new Set(["(below main)", "__libc_start_main@@GLIBC_2.34"]));
    expect(table.querySelectorAll("tr[data-startup]")).toHaveLength(2);
  });

  it("moves between the report filters' choices with the arrow keys", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const yours = screen.getByRole("radio", { name: "Your code (5)" });
    const all = screen.getByRole("radio", { name: /^All \(/ });
    expect(yours).toHaveAttribute("tabindex", "0");
    expect(all).toHaveAttribute("tabindex", "-1");
    yours.focus();
    fireEvent.keyDown(yours, { key: "ArrowRight" });
    expect(all).toHaveFocus();
    expect(profileViewStore.getState().scope).toBe("all");
  });

  it("captions the report filters at WCAG AA contrast", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const filters = screen.getByRole("region", { name: "Report filters" });
    // slate-500 on the panel was 3.9:1.
    for (const caption of ["Scope", "Min share", "Metric"]) expect(within(filters).getByText(caption)).toHaveClass("text-slate-400");
  });

  it("hides rows under the minimum share and shows them all on request", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const lines = screen.getByRole("table", { name: "Hot lines" });
    expect(within(lines).getByText(/showing 10 of 22/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("slider", { name: "Minimum share" }), { target: { value: "5" } });
    expect(within(lines).getByText(/showing 4 of 22/)).toBeInTheDocument();
    fireEvent.click(within(lines).getByRole("button", { name: "Show all" }));
    expect(profileViewStore.getState().minShare).toBe(0);
    expect(within(lines).queryByText(/showing/)).not.toBeInTheDocument();
    expect(within(lines).getAllByRole("row")).toHaveLength(23);
  });

  it("switches the active metric on a cache run, and only Ir on an Ir-only run", () => {
    showProfile("cache", true);
    render(<ProfilePanel />);
    const metric = (name: string) => screen.getByRole("radio", { name });
    expect(metric("Instructions (Ir)")).toHaveAttribute("aria-checked", "true");
    fireEvent.click(metric("L1 misses"));
    expect(profileViewStore.getState().metric).toBe("l1");
    expect(firstColumn(screen.getByRole("table", { name: "Functions" }))[0]).toBe("by_cols");
    expect(screen.getByRole("region", { name: "Cost breakdown" })).toHaveTextContent("Where the simulated L1 misses went");
    act(() => {
      profileStore.setState({ result: profileResponse("recursion") });
    });
    expect(profileViewStore.getState().metric).toBe("ir");
    expect(metric("Instructions (Ir)")).toHaveAttribute("aria-checked", "true");
    for (const name of ["Data accesses (Dr+Dw)", "L1 misses", "LL misses"]) expect(metric(name)).toBeDisabled();
  });

  it("hides the miss column the active metric already shows in Self, and sorts by Self instead", () => {
    showProfile("cache", true);
    render(<ProfilePanel />);
    const headers = (name: string) =>
      within(screen.getByRole("table", { name }))
        .getAllByRole("columnheader")
        .map((th) => th.textContent);
    const missHeaders = (name: string) => headers(name).filter((h) => h.startsWith("Simulated"));
    const metric = (name: string) => {
      fireEvent.click(screen.getByRole("radio", { name }));
    };
    for (const table of ["Functions", "Hot lines"]) expect(missHeaders(table)).toEqual(["Simulated L1 misses", "Simulated LL misses"]);
    metric("Data accesses (Dr+Dw)");
    for (const table of ["Functions", "Hot lines"]) expect(missHeaders(table)).toEqual(["Simulated L1 misses", "Simulated LL misses"]);

    const functions = screen.getByRole("table", { name: "Functions" });
    metric("Instructions (Ir)");
    fireEvent.click(within(functions).getByRole("button", { name: "Simulated L1 misses" }));
    fireEvent.click(within(functions).getByRole("button", { name: "Simulated L1 misses" }));
    expect(within(functions).getByRole("columnheader", { name: /Simulated L1 misses/ })).toHaveAttribute("aria-sort", "ascending");
    const ascendingByL1 = firstColumn(functions);

    metric("L1 misses");
    for (const table of ["Functions", "Hot lines"]) expect(missHeaders(table)).toEqual(["Simulated LL misses"]);
    expect(within(functions).getByRole("columnheader", { name: /^Self/ })).toHaveAttribute("aria-sort", "ascending");
    expect(firstColumn(functions)).toEqual(ascendingByL1);

    metric("LL misses");
    for (const table of ["Functions", "Hot lines"]) expect(missHeaders(table)).toEqual(["Simulated L1 misses"]);
    expect(within(functions).getByRole("columnheader", { name: /Simulated L1 misses/ })).toHaveAttribute("aria-sort", "ascending");
  });

  it("dashes a hot line's Inclusive whenever it equals Self in the active metric", () => {
    const helperCall = lineCost({ line: 3, calls: 1, self_cost: costs({ ir: 10, d1mr: 2 }), inclusive_cost: costs({ ir: 50, d1mr: 2 }) });
    const ownWork = lineCost({ line: 4, self_cost: costs({ ir: 40, d1mr: 8 }), inclusive_cost: costs({ ir: 40, d1mr: 8 }) });
    const missingCall = lineCost({ line: 5, calls: 1, self_cost: costs({ ir: 5, d1mr: 1 }), inclusive_cost: costs({ ir: 30, d1mr: 6 }) });
    const result = profileOf({
      cache: profileResponse("cache").cache,
      totals: costs({ ir: 100, d1mr: 10 }),
      user_self: costs({ ir: 55, d1mr: 11 }),
      functions: [functionCost({ self_cost: costs({ ir: 55, d1mr: 11 }), inclusive_cost: costs({ ir: 100, d1mr: 10 }) })],
      lines: [helperCall, ownWork, missingCall],
    });
    profileStore.setState({ status: "done", result, source: { code: CODE, stdin: "", simulateCache: true, bindNow: true }, failure: null, durationMs: 1 });
    profileViewStore.setState({ minShare: 0 });
    render(<ProfilePanel />);
    const lines = screen.getByRole("table", { name: "Hot lines" });
    const inclusiveByLine = () => Object.fromEntries(firstColumn(lines).map((line, i) => [line, columnTexts(lines, /Inclusive/)[i]]));
    let shown = inclusiveByLine();
    expect(shown["4"]).toBe("—");
    expect(shown["3"]).not.toBe("—");
    expect(shown["5"]).not.toBe("—");
    fireEvent.click(screen.getByRole("radio", { name: "L1 misses" }));
    shown = inclusiveByLine();
    expect(shown["3"]).toBe("—");
    expect(shown["4"]).toBe("—");
    expect(shown["5"]).not.toBe("—");
    expect(within(lines).getAllByTitle(/^Same as self: nothing beyond this line's own L1 misses/)).toHaveLength(2);
  });

  it("shows where the cost went and jumps to a function from the breakdown", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const breakdown = screen.getByRole("region", { name: "Cost breakdown" });
    expect(breakdown).toHaveTextContent("Where the Ir went");
    expect(breakdown).toHaveTextContent("Library");
    expect(screen.queryByRole("region", { name: "Simulated access distribution" })).not.toBeInTheDocument();
    fireEvent.click(within(breakdown).getByRole("button", { name: /^fib: .* Show line 6 in the editor$/ }));
    expect(editorStore.getState().reveal?.line).toBe(6);
  });

  it("shows the simulated reference mix and hit/miss split for a cache run", () => {
    showProfile("cache", true);
    render(<ProfilePanel />);
    const mix = screen.getByRole("region", { name: "Simulated access distribution" });
    expect(mix).toHaveTextContent("Simulated memory references");
    for (const label of ["Instruction fetches (Ir)", "Data reads (Dr)", "Data writes (Dw)", "L1 hits", "L1 misses", "LL hits", "LL misses"]) expect(mix).toHaveTextContent(label);
  });

  it("shows Ir per call and dashes for figures that say nothing", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const functions = screen.getByRole("table", { name: "Functions" });
    const header = within(functions).getByRole("columnheader", { name: /Ir \/ call/ });
    expect(within(header).getByRole("button")).toHaveAttribute("title", expect.stringContaining("divided by its number of calls"));
    expect(columnTexts(functions, /Ir \/ call/)[0]).toBe("16.5");
    fireEvent.change(screen.getByRole("slider", { name: "Minimum share" }), { target: { value: "0" } });
    const lines = screen.getByRole("table", { name: "Hot lines" });
    const calls = columnTexts(lines, /Calls/);
    const inclusive = columnTexts(lines, /Inclusive/);
    expect(calls).toContain("—");
    expect(calls).not.toContain("0");
    expect(inclusive).toContain("—");
  });

  it("shows each hot line's code from the profiled source, even after edits", () => {
    showProfile("recursion", false, recursionSource);
    render(<ProfilePanel />);
    const lines = screen.getByRole("table", { name: "Hot lines" });
    const codes = within(lines).getAllByTestId("hot-line-code");
    expect(codes[0]).toHaveTextContent("return n < 2 ? n : fib(n - 1) + fib(n - 2);");
    expect(codes[0]).toHaveAttribute("title", "return n < 2 ? n : fib(n - 1) + fib(n - 2);");
    act(() => {
      workspaceStore.setState({ code: `// a new first line\n${recursionSource}` });
    });
    expect(within(lines).getAllByTestId("hot-line-code")[0]).toHaveTextContent("return n < 2 ? n : fib(n - 1) + fib(n - 2);");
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
    expect(summary).toHaveTextContent("Instructions (Ir)375,748");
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

  it("lists every hot line on Show all, past the first fifty", () => {
    const lines = Array.from({ length: 60 }, (_, i) => lineCost({ line: i + 1, self_cost: costs({ ir: 100 }), inclusive_cost: costs({ ir: 100 }) }));
    workspaceStore.setState({ code: CODE });
    profileStore.setState({
      status: "done",
      result: profileOf({ lines, totals: costs({ ir: 6000 }), user_self: costs({ ir: 6000 }) }),
      source: { code: CODE, stdin: "", simulateCache: false, bindNow: true },
      failure: null,
      durationMs: 10,
    });
    render(<ProfilePanel />);
    const table = screen.getByRole("table", { name: "Hot lines" });
    expect(within(table).getAllByRole("row")).toHaveLength(51);
    expect(within(table).getByText(/showing 50 of 60/)).toBeInTheDocument();
    fireEvent.click(within(table).getByRole("button", { name: "Show all" }));
    expect(within(table).getAllByRole("row")).toHaveLength(61);
    expect(within(table).queryByText(/showing/)).not.toBeInTheDocument();
  });

  it("flags run options that differ from the ones the profile shown ran with", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    expect(screen.queryByText("options changed")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Simulate cache" }));
    expect(screen.getByText("options changed")).toHaveAttribute("title", expect.stringContaining("Re-run"));
    fireEvent.click(screen.getByRole("checkbox", { name: "Simulate cache" }));
    expect(screen.queryByText("options changed")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Resolve symbols before main" }));
    expect(screen.getByText("options changed")).toBeInTheDocument();
  });

  it("falls back to sorting by Self when the call graph turns unreliable under a Calls sort", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const table = screen.getByRole("table", { name: "Functions" });
    const bySelf = firstColumn(table);
    fireEvent.click(within(table).getByRole("button", { name: /Calls/ }));
    expect(firstColumn(table)).not.toEqual(bySelf);
    act(() => {
      profileStore.setState({ result: { ...profileResponse("recursion"), call_graph_reliable: false } });
    });
    // The share filter also changes without a call graph: the sort itself is what falls back.
    expect(within(table).getByRole("columnheader", { name: /Self/ })).toHaveAttribute("aria-sort", "descending");
  });

  it("flips Self on the first click after a hidden column fell back to it", () => {
    showProfile("recursion");
    render(<ProfilePanel />);
    const table = screen.getByRole("table", { name: "Functions" });
    fireEvent.click(within(table).getByRole("button", { name: /Calls/ }));
    act(() => {
      profileStore.setState({ result: { ...profileResponse("recursion"), call_graph_reliable: false } });
    });
    const self = () => within(table).getByRole("columnheader", { name: /Self/ });
    expect(self()).toHaveAttribute("aria-sort", "descending");
    fireEvent.click(within(self()).getByRole("button"));
    expect(self()).toHaveAttribute("aria-sort", "ascending");
  });

  it("caps the hot lines at fifty again for a new profile after Show all", () => {
    const lines = Array.from({ length: 60 }, (_, i) => lineCost({ line: i + 1, self_cost: costs({ ir: 100 }), inclusive_cost: costs({ ir: 100 }) }));
    const profile = () => profileOf({ lines, totals: costs({ ir: 6000 }), user_self: costs({ ir: 6000 }) });
    workspaceStore.setState({ code: CODE });
    profileStore.setState({ status: "done", result: profile(), source: { code: CODE, stdin: "", simulateCache: false, bindNow: true }, failure: null, durationMs: 10 });
    render(<ProfilePanel />);
    const table = () => screen.getByRole("table", { name: "Hot lines" });
    fireEvent.click(within(table()).getByRole("button", { name: "Show all" }));
    expect(within(table()).getAllByRole("row")).toHaveLength(61);
    act(() => {
      profileStore.setState({ result: profile() });
    });
    expect(within(table()).getAllByRole("row")).toHaveLength(51);
    expect(within(table()).getByText(/showing 50 of 60/)).toBeInTheDocument();
  });

  it("hides calls and inclusive costs when the call graph is unreliable (arm64)", () => {
    showProfile("recursion");
    profileStore.setState({ result: { ...profileResponse("recursion"), call_graph_reliable: false } });
    render(<ProfilePanel />);
    expect(screen.getByRole("region", { name: "Call graph unavailable" })).toHaveTextContent("call counts and inclusive costs are hidden");
    for (const name of ["Functions", "Hot lines"]) {
      const table = screen.getByRole("table", { name });
      expect(within(table).queryByRole("columnheader", { name: /Calls/ })).not.toBeInTheDocument();
      expect(within(table).queryByRole("columnheader", { name: /Ir \/ call/ })).not.toBeInTheDocument();
      expect(within(table).queryByRole("columnheader", { name: /Inclusive/ })).not.toBeInTheDocument();
      expect(within(table).getByRole("columnheader", { name: /Self/ })).toBeInTheDocument();
    }
    expect(screen.getByRole("region", { name: "Profile summary" })).toHaveTextContent("Instructions (Ir)375,748");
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
      source: { code: CODE, stdin: "", simulateCache: false, bindNow: true },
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
