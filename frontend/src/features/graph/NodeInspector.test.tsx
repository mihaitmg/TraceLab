import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { viewOf } from "../../test/graphFixtures";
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

  it("closes", () => {
    const { onClose } = setup("dijkstra_active_edge", "vertex-0", "logical");
    expect(screen.getByText("No local or struct pointer references this node.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close node inspector" }));
    expect(onClose).toHaveBeenCalledOnce();
  });
});
