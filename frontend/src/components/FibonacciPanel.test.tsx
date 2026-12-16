import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import FibonacciPanel, { legLabel } from "./FibonacciPanel";
import type { FibonacciReport, FibLevel } from "../types";

function level(overrides: Partial<FibLevel> = {}): FibLevel {
  return {
    ratio: 0.5,
    label: "50%",
    price: 11,
    kind: "retracement",
    ...overrides,
  };
}

function report(overrides: Partial<FibonacciReport> = {}): FibonacciReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    bars: 120,
    close: 11,
    leg: {
      direction: "up",
      origin_ms: 1_000,
      end_ms: 2_000,
      low: 8,
      high: 14,
      change_pct: 75,
    },
    levels: [
      level({ ratio: 0.236, label: "23.6%", price: 12.584 }),
      level(),
      level({ ratio: 1.272, label: "127.2%", price: 15.632, kind: "extension" }),
    ],
    current_zone: "38.2% – 50%",
    retracement_pct: 50,
    nearest_level: level(),
    distance_pct: 0,
    ...overrides,
  };
}

describe("FibonacciPanel", () => {
  it("shows the swing, the zone, and every ladder rung", () => {
    render(<FibonacciPanel report={report()} />);

    expect(screen.getByText(/Up leg · 8\.00 – 14\.00 · \+75\.00%/)).toBeInTheDocument();
    expect(screen.getByTestId("fib-zone")).toHaveTextContent("Zone 38.2% – 50%");
    expect(screen.getByTestId("fib-zone")).toHaveTextContent("Retracement 50.0%");
    expect(screen.getByTestId("fib-zone")).toHaveTextContent(
      "Nearest 50% @ 11.00 (0.00% away)",
    );
    const rows = screen.getAllByTestId("fib-level-row");
    expect(rows).toHaveLength(3);
    expect(rows[2]).toHaveTextContent("127.2% ext");
    expect(rows[2]).toHaveTextContent("15.63");
  });

  it("explains a window without a confirmed swing", () => {
    render(
      <FibonacciPanel
        report={report({
          leg: null,
          levels: [],
          current_zone: null,
          retracement_pct: null,
          nearest_level: null,
          distance_pct: null,
        })}
      />,
    );

    expect(screen.getByText(/No confirmed swing/)).toBeInTheDocument();
    expect(screen.queryAllByTestId("fib-level-row")).toHaveLength(0);
  });

  it("shows a load error", () => {
    render(<FibonacciPanel report={null} error="boom" />);

    expect(screen.getByRole("alert")).toHaveTextContent("boom");
  });
});

describe("legLabel", () => {
  it("formats a down leg with its sign", () => {
    expect(
      legLabel({
        direction: "down",
        origin_ms: 0,
        end_ms: 1,
        low: 6,
        high: 13,
        change_pct: -53.846,
      }),
    ).toBe("Down leg · 6.00 – 13.00 · -53.85%");
  });
});
