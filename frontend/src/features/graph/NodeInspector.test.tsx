import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { editorStore } from "../../session/editorStore";
import { snapshot } from "../../test/builders";
import { heapNode, viewOf } from "../../test/graphFixtures";
import { buildViewGraph } from "./graphModel";
import { NodeInspector } from "./NodeInspector";

function setup(name: string, id: string, view: "physical" | "logical" = "physical") {
  const graph = viewOf(name, view);
  const node = graph.nodes.find((n) => n.id === id);
  if (!node) throw new Error(`missing node ${id}`);
  const onSelect = vi.fn();
  const onClose = vi.fn();
  render(<NodeInspector node={node} graph={graph} onSelect={onSelect} onClose={onClose} />);
  return { onSelect, onClose };
}

describe("NodeInspector", () => {
  it("shows address, type, lifecycle state, references and fields", () => {
    setup("avl_tree", "0x405030");
    const panel = screen.getByRole("region", { name: "Selected node" });
    expect(within(panel).getByText("0x405030")).toBeInTheDocument();
    expect(within(panel).getByText("LIVE")).toBeInTheDocument();
    expect(within(panel).getByText("key")).toBeInTheDocument();
    expect(within(panel).getByTitle("Select 0x405010")).toHaveTextContent("left");
  });

  it("selects the referencing block and pointer targets", () => {
    const { onSelect } = setup("avl_tree", "0x405030");
    fireEvent.click(screen.getByTitle("Select 0x405010"));
    expect(onSelect).toHaveBeenLastCalledWith("0x405010");
    fireEvent.click(screen.getByTitle("Select the block at 0x405050"));
    expect(onSelect).toHaveBeenLastCalledWith("0x405050");
  });

  it("shows freed and dangling states with the free() call", () => {
    setup("uaf_after_free", "0x405030");
    expect(screen.getByText("FREED")).toBeInTheDocument();
    expect(screen.getByText("DANGLING")).toBeInTheDocument();
    expect(screen.getByText("Freed by free(gone)")).toBeInTheDocument();
    expect(screen.getByText("gone ↓")).toBeInTheDocument();
  });

  it("clicking the allocation site reveals its line", () => {
    const leaked = heapNode("0x4052a0", {
      status: "leaked",
      allocation: { line: 13, function: "make_link", size: 16, step: 4 },
      leak: { line: 30, function: "main", step: 12, kind: "definite", holder: null },
    });
    const graph = buildViewGraph({ frame: snapshot(12, { graph: { nodes: [leaked], edges: [], logical_graph: null } }), history: [], requested: "physical" });
    render(<NodeInspector node={graph.nodes[0]!} graph={graph} onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByText("LEAKED")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Allocated at line 13 in make_link() · 16 B · step 4" }));
    expect(editorStore.getState().reveal).toMatchObject({ line: 13, tone: "warning" });
    fireEvent.click(screen.getByRole("button", { name: "Lost at line 30 in main() · step 12" }));
    expect(editorStore.getState().reveal).toMatchObject({ line: 30, tone: "warning" });
  });

  it("shows a block lost before the recording window as plain text, not a link", () => {
    const leaked = heapNode("0x4052a0", { status: "leaked", leak: { line: 0, function: "", step: 0, kind: "definite", holder: "" } });
    const graph = buildViewGraph({ frame: snapshot(12, { graph: { nodes: [leaked], edges: [], logical_graph: null } }), history: [], requested: "physical" });
    render(<NodeInspector node={graph.nodes[0]!} graph={graph} onSelect={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByText("Lost before the recording window opened")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Lost/ })).toBeNull();
    expect(screen.queryByText(/line 0/)).toBeNull();
  });

  it("closes", () => {
    const { onClose } = setup("dijkstra_active_edge", "vertex-0", "logical");
    expect(screen.getByText("No local or struct pointer references this node.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close node inspector" }));
    expect(onClose).toHaveBeenCalledOnce();
  });
});
