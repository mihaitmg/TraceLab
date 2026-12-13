import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { auditStore } from "../../session/auditStore";
import { editorStore } from "../../session/editorStore";
import { workspaceStore } from "../../session/workspaceStore";
import { type AuditFixture, auditResponse } from "../../test/auditFixtures";
import { AuditPanel } from "./AuditPanel";

const CODE = "int main(void) { return 0; }\n";
const actions = { run: auditStore.getState().run, cancel: auditStore.getState().cancel };

function showReport(name: AuditFixture, source = { code: CODE, stdin: "" }) {
  auditStore.setState({ status: "done", result: auditResponse(name), source, failure: null, durationMs: 1234 });
}

beforeEach(() => {
  workspaceStore.setState({ code: CODE, stdin: "" });
  auditStore.getState().clear();
});

afterEach(() => {
  auditStore.setState(actions);
  auditStore.getState().clear();
});

describe("AuditPanel", () => {
  it("offers to run an audit of the current source", () => {
    const run = vi.fn();
    auditStore.setState({ run });
    render(<AuditPanel />);
    expect(screen.getByText("No memory audit yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run audit" }));
    expect(run).toHaveBeenCalledWith(CODE, "");
  });

  it("shows progress and lets the user cancel", () => {
    const cancel = vi.fn();
    auditStore.setState({ status: "running", cancel });
    render(<AuditPanel />);
    expect(screen.getByRole("status")).toHaveTextContent("Running the program under Valgrind Memcheck");
    fireEvent.click(screen.getByRole("button", { name: "Cancel audit" }));
    expect(cancel).toHaveBeenCalled();
  });

  it("summarises leak categories, heap balance and the error count", () => {
    showReport("categories");
    render(<AuditPanel />);
    expect(screen.getByRole("region", { name: "Audit verdict" })).toHaveTextContent("1 memory error · 96 B leaked · 16 B still reachable");
    const summary = screen.getByRole("region", { name: "Audit summary" });
    expect(within(summary).getByTitle(/No pointer to the block remains/)).toHaveTextContent("Definitely lost16 Bin 1 block");
    expect(within(summary).getByTitle(/interior pointer/)).toHaveTextContent("64 B");
    expect(summary).toHaveTextContent("6 / 2");
    expect(summary).toHaveTextContent("4,224 B allocated · 4 blocks never freed");
    expect(summary).toHaveTextContent("In use at exit112 Bin 4 blocks");
    expect(summary).toHaveTextContent("Memory errors1");
    expect(screen.getByRole("button", { name: "Re-run audit" })).toBeInTheDocument();
  });

  it("lists diagnostics by category with their stack traces", () => {
    showReport("categories");
    render(<AuditPanel />);
    const list = screen.getByRole("region", { name: "Diagnostics" });
    expect(within(list).getByText("Invalid memory access")).toBeInTheDocument();
    expect(within(list).getAllByRole("article")).toHaveLength(5);
    const write = within(list).getByRole("article", { name: "Invalid write diagnostic" });
    expect(write).toHaveTextContent("Address 0x4bfd1c0 is 0 bytes after a block of size 16 alloc'd");
    const leak = within(list).getByRole("article", { name: "Indirectly lost diagnostic" });
    const frames = within(within(leak).getByRole("list", { name: "Stack trace" })).getAllByRole("listitem");
    expect(frames.map((f) => f.textContent)).toEqual(["#0mallocvg_replace_malloc.c:446", "#1make_linktarget.c:13", "#2maintarget.c:29"]);
    expect(within(frames[0]!).queryByRole("button")).toBeNull();
  });

  it("jumps to the source line from a location or a user stack frame", () => {
    showReport("categories");
    render(<AuditPanel />);
    const write = screen.getByRole("article", { name: "Invalid write diagnostic" });
    // The header chip names the location (and function); the stack frame repeats it.
    const [chip, frame] = within(write).getAllByTitle("Show line 35 in the editor");
    expect(chip).toHaveTextContent("target.c:35 in main()");
    fireEvent.click(chip!);
    expect(editorStore.getState().reveal).toMatchObject({ line: 35, tone: "error" });
    const before = editorStore.getState().reveal?.nonce ?? 0;
    fireEvent.click(frame!);
    expect(editorStore.getState().reveal?.nonce).toBe(before + 1);
    const leak = screen.getByRole("article", { name: "Indirectly lost diagnostic" });
    fireEvent.click(within(leak).getByTitle("Show line 29 in the editor"));
    expect(editorStore.getState().reveal).toMatchObject({ line: 29, tone: "warning" });
  });

  it("renders each aux note with its own clickable stack", () => {
    showReport("leak_and_uaf");
    render(<AuditPanel />);
    const read = screen.getByRole("article", { name: "Invalid read diagnostic" });
    const freed = within(read).getByRole("list", { name: /free'd$/ });
    expect(within(freed).getAllByRole("listitem").map((f) => f.textContent)).toEqual(["#0freevg_replace_malloc.c:989", "#1maintarget.c:16"]);
    const allocated = within(read).getByRole("list", { name: "Block was alloc'd at" });
    // leak_and_uaf.c line 13: `struct Cell *gone = malloc(sizeof(struct Cell));`
    fireEvent.click(within(allocated).getByTitle("Show line 13 in the editor"));
    expect(editorStore.getState().reveal).toMatchObject({ line: 13, tone: "error" });
  });

  it("heap sites table lists sites by allocated bytes and jumps on click", () => {
    showReport("categories");
    render(<AuditPanel />);
    const table = screen.getByRole("table", { name: "Allocation sites" });
    const rows = within(table).getAllByRole("row").slice(1);
    // printf's stdio buffer (4,096 B on line 38) outweighs every malloc of the program.
    expect(rows.map((row) => within(row).getAllByRole("cell")[0]!.textContent)).toEqual(["38", "24", "13", "33", "36"]);
    expect(rows[2]).toHaveTextContent("make_link348 B—48 B (3 blocks)malloc");
    fireEvent.click(within(rows[2]!).getByTitle("Show line 13 in the editor"));
    expect(editorStore.getState().reveal).toMatchObject({ line: 13 });
  });

  it("hides the heap sites table when heap_sites is empty", () => {
    showReport("clean");
    render(<AuditPanel />);
    expect(screen.queryByRole("table", { name: "Allocation sites" })).toBeNull();
  });

  it("opens the raw Valgrind report in a drawer", () => {
    showReport("leak_and_uaf");
    render(<AuditPanel />);
    const toggle = screen.getByRole("button", { name: /Raw Valgrind report/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText(/LEAK SUMMARY/)).toBeNull();
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/LEAK SUMMARY/)).toBeInTheDocument();
  });

  it("passes a clean program", () => {
    showReport("clean");
    render(<AuditPanel />);
    expect(screen.getByRole("region", { name: "Audit verdict" })).toHaveTextContent("No memory errors or leaks");
    expect(screen.queryByRole("region", { name: "Diagnostics" })).toBeNull();
  });

  it("shows compiler output when the program does not compile", () => {
    showReport("compile_error");
    render(<AuditPanel />);
    expect(screen.getByRole("region", { name: "Audit verdict" })).toHaveTextContent("Compilation failed");
    expect(screen.getByText(/undeclared \(first use in this function\)/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Audit summary" })).toBeNull();
  });

  it("still lists the diagnostics read before Valgrind failed", () => {
    const stopped = { ...auditResponse("categories"), status: "error" as const, is_clean: false, detail: "Memcheck ran out of memory and stopped before finishing its report." };
    auditStore.setState({ status: "done", result: stopped, source: { code: CODE, stdin: "" }, failure: null, durationMs: 1 });
    render(<AuditPanel />);
    expect(screen.getByRole("region", { name: "Audit verdict" })).toHaveTextContent("Audit failedMemcheck ran out of memory");
    expect(within(screen.getByRole("region", { name: "Diagnostics" })).getAllByRole("article")).toHaveLength(5);
    expect(screen.queryByRole("region", { name: "Audit summary" })).toBeNull();
  });

  it("still lists the diagnostics reported before a timeout", () => {
    const timedOut = { ...auditResponse("categories"), status: "timeout" as const, is_clean: false, detail: "Memcheck exceeded 8s and was stopped; only diagnostics reported before the cut-off are shown." };
    auditStore.setState({ status: "done", result: timedOut, source: { code: CODE, stdin: "" }, failure: null, durationMs: 1 });
    render(<AuditPanel />);
    expect(screen.getByRole("region", { name: "Audit verdict" })).toHaveTextContent("Audit timed out");
    expect(within(screen.getByRole("region", { name: "Diagnostics" })).getAllByRole("article")).toHaveLength(5);
    expect(screen.queryByRole("region", { name: "Audit summary" })).toBeNull();
  });

  it("explains a completed report that was cut off", () => {
    const cut = { ...auditResponse("clean"), is_clean: false, detail: "The Memcheck report was cut off; only the diagnostics read are shown." };
    auditStore.setState({ status: "done", result: cut, source: { code: CODE, stdin: "" }, failure: null, durationMs: 1 });
    render(<AuditPanel />);
    const banner = screen.getByRole("region", { name: "Audit verdict" });
    expect(banner).toHaveTextContent("INCOMPLETE");
    expect(banner).toHaveTextContent("The Memcheck report was cut off");
  });

  it("flags a report whose source has changed since", () => {
    showReport("clean", { code: "int main(void) { return 1; }\n", stdin: "" });
    render(<AuditPanel />);
    expect(screen.getByText("outdated: source changed")).toBeInTheDocument();
  });

  it("explains request failures", () => {
    auditStore.setState({ status: "failed", failure: { kind: "busy", title: "Server busy", detail: "Try again in a moment." } });
    render(<AuditPanel />);
    expect(screen.getByRole("alert")).toHaveTextContent("Server busyTry again in a moment.");
  });
});
