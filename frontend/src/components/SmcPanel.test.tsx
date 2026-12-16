import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import SmcPanel, { blockStatus, gapStatus } from "./SmcPanel";
import type { FairValueGap, OrderBlock, SmcReport } from "../types";

function gap(overrides: Partial<FairValueGap> = {}): FairValueGap {
  return {
    kind: "bullish",
    top: 102,
    bottom: 100,
    open_time_ms: 1_000,
    filled_pct: 0,
    mitigated: false,
    filled: false,
    mitigated_at_ms: null,
    ...overrides,
  };
}

function block(overrides: Partial<OrderBlock> = {}): OrderBlock {
  return {
    kind: "bullish",
    top: 99,
    bottom: 97,
    open_time_ms: 2_000,
    mitigated: false,
    invalidated: false,
    mitigated_at_ms: null,
    ...overrides,
  };
}

function report(overrides: Partial<SmcReport> = {}): SmcReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    bars: 120,
    close: 101,
    fvgs: [gap()],
    order_blocks: [block()],
    nearest_gap_above: gap({ top: 104, bottom: 103 }),
    nearest_gap_below: gap({ top: 99, bottom: 98, kind: "bearish" }),
    ...overrides,
  };
}

describe("SmcPanel", () => {
  it("lists gaps with their fill state", () => {
    render(
      <SmcPanel
        report={report({
          fvgs: [
            gap({ open_time_ms: 1, kind: "bullish" }),
            gap({ open_time_ms: 2, mitigated: true, filled_pct: 50 }),
            gap({ open_time_ms: 3, mitigated: true, filled: true, filled_pct: 100 }),
          ],
        })}
      />,
    );

    const statuses = screen.getAllByTestId("smc-gap-status");
    expect(statuses.map((row) => row.textContent)).toEqual([
      "filled",
      "mitigated 50%",
      "live",
    ]);
    expect(screen.getAllByTestId("smc-gap-row")).toHaveLength(3);
  });

  it("lists order blocks with their lifecycle state", () => {
    render(
      <SmcPanel
        report={report({
          order_blocks: [
            block({ open_time_ms: 1 }),
            block({ open_time_ms: 2, mitigated: true }),
            block({ open_time_ms: 3, mitigated: true, invalidated: true }),
          ],
        })}
      />,
    );

    const rows = screen.getAllByTestId("smc-block-row");
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining("invalidated"),
      expect.stringContaining("mitigated"),
      expect.stringContaining("live"),
    ]);
  });

  it("shows the nearest live gap on each side of the close", () => {
    render(<SmcPanel report={report()} />);

    const nearest = screen.getByTestId("smc-nearest");
    expect(nearest).toHaveTextContent("Close 101.00");
    expect(screen.getByText(/Above/)).toHaveTextContent("103.00 – 104.00");
    expect(screen.getByText(/Below/)).toHaveTextContent("98.00 – 99.00");
  });

  it("dashes the nearest fields when no live gap exists", () => {
    render(
      <SmcPanel
        report={report({ nearest_gap_above: null, nearest_gap_below: null })}
      />,
    );

    expect(screen.getByText(/Above/)).toHaveTextContent("Above —");
    expect(screen.getByText(/Below/)).toHaveTextContent("Below —");
  });

  it("explains an empty window instead of rendering empty lists", () => {
    render(<SmcPanel report={report({ fvgs: [], order_blocks: [] })} />);

    expect(screen.getByText(/No imbalances/)).toBeInTheDocument();
    expect(screen.getByText(/No displacement/)).toBeInTheDocument();
  });

  it("shows a load error", () => {
    render(<SmcPanel report={null} error="boom" />);

    expect(screen.getByRole("alert")).toHaveTextContent("boom");
  });
});

describe("smc helpers", () => {
  it("labels the gap lifecycle", () => {
    expect(gapStatus(gap())).toBe("live");
    expect(gapStatus(gap({ mitigated: true, filled_pct: 25 }))).toBe(
      "mitigated 25%",
    );
    expect(gapStatus(gap({ mitigated: true, filled: true, filled_pct: 100 }))).toBe(
      "filled",
    );
  });

  it("labels the block lifecycle", () => {
    expect(blockStatus(block())).toBe("live");
    expect(blockStatus(block({ mitigated: true }))).toBe("mitigated");
    expect(blockStatus(block({ mitigated: true, invalidated: true }))).toBe(
      "invalidated",
    );
  });
});
