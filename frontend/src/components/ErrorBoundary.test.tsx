import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ErrorBoundary } from "./ErrorBoundary";

let broken = true;

function Panel() {
  if (broken) throw new TypeError("Cannot read properties of undefined (reading 'find')");
  return <p>panel drawn</p>;
}

beforeEach(() => {
  broken = true;
  // React reports every caught render error on the console.
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ErrorBoundary", () => {
  it("renders its children while nothing throws", () => {
    broken = false;
    render(
      <ErrorBoundary>
        <Panel />
      </ErrorBoundary>,
    );
    expect(screen.getByText("panel drawn")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("replaces a crashed tree with a readable diagnostic instead of a blank screen", () => {
    render(
      <ErrorBoundary resetHint="Your source code is kept.">
        <Panel />
      </ErrorBoundary>,
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("TraceLab could not draw this view");
    expect(alert).toHaveTextContent("TypeError: Cannot read properties of undefined (reading 'find')");
    expect(alert).toHaveTextContent("Your source code is kept.");
    expect(screen.getByText("Component stack")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reset view" })).toBeInTheDocument();
  });

  it("runs the reset action and draws the children again", () => {
    const onReset = vi.fn(() => {
      broken = false;
    });
    render(
      <ErrorBoundary onReset={onReset}>
        <Panel />
      </ErrorBoundary>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Reset view" }));
    expect(onReset).toHaveBeenCalledOnce();
    expect(screen.getByText("panel drawn")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows the diagnostic again when the children still throw after a reset", () => {
    render(
      <ErrorBoundary>
        <Panel />
      </ErrorBoundary>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Reset view" }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("describes a non-Error throw", () => {
    function Thrower(): never {
      // eslint-disable-next-line @typescript-eslint/only-throw-error -- the case under test
      throw "plain string";
    }
    render(
      <ErrorBoundary>
        <Thrower />
      </ErrorBoundary>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Error: plain string");
  });
});
