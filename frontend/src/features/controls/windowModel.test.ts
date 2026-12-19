import { describe, expect, it } from "vitest";
import { completed, snapshot } from "../../test/builders";
import {
  describeWindow,
  neverReachedNotice,
  ordinal,
  parseWindowFields,
  windowEdges,
  windowLabel,
} from "./windowModel";

const outcome = (
  over: Partial<{
    start_reached: boolean;
    stop_reached: boolean;
    stop_line: number | null;
    tail_fast_forwarded: boolean;
  }> = {},
) => ({
  start_reached: true,
  stop_reached: false,
  stop_line: null,
  tail_fast_forwarded: false,
  ...over,
});

describe("window model", () => {
  it.each([
    [1, "1st"],
    [2, "2nd"],
    [3, "3rd"],
    [4, "4th"],
    [11, "11th"],
    [12, "12th"],
    [13, "13th"],
    [21, "21st"],
    [112, "112th"],
  ])("ordinal(%i) is %s", (n, text) => {
    expect(ordinal(n)).toBe(text);
  });

  it("describes and labels a window", () => {
    expect(describeWindow({ start: { line: 42, hit: 3 } })).toBe(
      "Records from line 42 (3rd hit)",
    );
    expect(
      describeWindow({
        start: { line: 42, hit: 3 },
        stop: { line: 80, hit: 1 },
      }),
    ).toBe("Records from line 42 (3rd hit) to line 80 (1st hit)");
    expect(describeWindow({ stop: { line: 80 } })).toBe(
      "Records until line 80 (1st hit)",
    );
    expect(describeWindow(null)).toBe("Records the whole run");
    expect(
      windowLabel({ start: { line: 42, hit: 3 }, stop: { line: 80, hit: 1 } }),
    ).toBe("Window: L42 → L80");
    expect(windowLabel({ start: { line: 42, hit: 1 } })).toBe(
      "Window: L42 → end",
    );
    expect(windowLabel(null)).toBe("Window");
  });

  it("finds the fast-forwarded edges of a recording", () => {
    const opened = [
      snapshot(1, { window: { start_line: 4, hit: 2 } }),
      snapshot(2),
    ];
    expect(
      windowEdges(
        opened,
        completed(2, {
          window: outcome({
            stop_reached: true,
            stop_line: 9,
            tail_fast_forwarded: true,
          }),
        }),
      ),
    ).toEqual({ fastForwardedBefore: true, fastForwardedAfter: true });
    expect(windowEdges([snapshot(1)], completed(1))).toEqual({
      fastForwardedBefore: false,
      fastForwardedAfter: false,
    });
    expect(windowEdges([], null)).toEqual({
      fastForwardedBefore: false,
      fastForwardedAfter: false,
    });
  });

  it("explains a start that was never reached", () => {
    const window = { start: { line: 42, hit: 3 } };
    expect(
      neverReachedNotice(
        completed(0, { window: outcome({ start_reached: false }) }),
        window,
      ),
    ).toBe(
      "The window's start (line 42, hit 3) was never reached; the program exited with code 0.",
    );
    expect(
      neverReachedNotice(
        completed(0, {
          window: outcome({ start_reached: false }),
          exit_code: null,
          signal: "SIGSEGV",
        }),
        window,
      ),
    ).toBe(
      "The window's start (line 42, hit 3) was never reached; the program was killed by SIGSEGV.",
    );
    expect(
      neverReachedNotice(completed(3, { window: outcome() }), window),
    ).toBeNull();
    expect(neverReachedNotice(completed(3), window)).toBeNull();
  });

  it("parses the popover's fields", () => {
    expect(
      parseWindowFields(
        { startLine: "4", startHit: "", stopLine: "", stopHit: "" },
        10,
      ),
    ).toEqual({ start: { line: 4, hit: 1 }, stop: null });
    expect(
      parseWindowFields(
        { startLine: "", startHit: "", stopLine: "", stopHit: "" },
        10,
      ),
    ).toBeNull();
    expect(
      parseWindowFields(
        { startLine: "11", startHit: "", stopLine: "", stopHit: "" },
        10,
      ),
    ).toBe("The start line must be between 1 and 10.");
    expect(
      parseWindowFields(
        { startLine: "", startHit: "", stopLine: "3", stopHit: "0" },
        10,
      ),
    ).toBe("The stop hit must be between 1 and 1,000,000.");
  });

  it("refuses a hit typed without its line", () => {
    expect(
      parseWindowFields(
        { startLine: "", startHit: "2", stopLine: "", stopHit: "" },
        10,
      ),
    ).toBe("The start hit needs a start line.");
    expect(
      parseWindowFields(
        { startLine: "", startHit: " ", stopLine: "", stopHit: "" },
        10,
      ),
    ).toBeNull();
  });
});
