import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PatternStatsPanel, { edgeText, winRateText } from "./PatternStatsPanel";
import type { PatternEdge, PatternStatsReport } from "../types";

const { getPatternStats } = vi.hoisted(() => ({ getPatternStats: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getPatternStats } }));

function row(overrides: Partial<PatternEdge> = {}): PatternEdge {
  return {
    pattern: "hammer",
    direction: "bullish",
    hits: 4,
    horizons: [
      { horizon: 1, samples: 4, mean_return_pct: 0.2, edge_pct: 0.2, win_rate_pct: 75 },
      { horizon: 3, samples: 3, mean_return_pct: 0.5, edge_pct: 0.5, win_rate_pct: 66.7 },
      { horizon: 5, samples: 2, mean_return_pct: -0.1, edge_pct: -0.1, win_rate_pct: 50 },
    ],
    ...overrides,
  };
}

function report(overrides: Partial<PatternStatsReport> = {}): PatternStatsReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    bars: 200,
    hits: 5,
    horizons: [1, 3, 5],
    rows: [
      row(),
      row({
        pattern: "doji",
        direction: "neutral",
        hits: 1,
        horizons: [
          { horizon: 1, samples: 0, mean_return_pct: null, edge_pct: null, win_rate_pct: null },
          { horizon: 3, samples: 0, mean_return_pct: null, edge_pct: null, win_rate_pct: null },
          { horizon: 5, samples: 0, mean_return_pct: null, edge_pct: null, win_rate_pct: null },
        ],
      }),
    ],
    ...overrides,
  };
}

beforeEach(() => {
  getPatternStats.mockReset().mockResolvedValue(report());
});

describe("PatternStatsPanel", () => {
  it("reads the symbol and renders one ranked row per pattern", async () => {
    render(<PatternStatsPanel interval="1h" />);

    await screen.findByText(/Pattern edge — BTCUSDT \(1h\)/);
    expect(getPatternStats).toHaveBeenCalledWith("BTCUSDT", "1h");
    const rows = screen.getAllByTestId("pattern-stat-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("hammer");
    expect(rows[0]).toHaveTextContent("+0.50%");
    expect(rows[0]).toHaveTextContent("67%");
  });

  it("loads another symbol on submit", async () => {
    render(<PatternStatsPanel interval="1h" />);

    await screen.findByText(/Pattern edge/);
    fireEvent.change(screen.getByLabelText("Symbol"), {
      target: { value: " ethusdt " },
    });
    fireEvent.click(screen.getByText("Load"));

    await screen.findByText(/Pattern edge — ETHUSDT/);
    expect(getPatternStats).toHaveBeenLastCalledWith("ETHUSDT", "1h");
  });

  it("explains an empty window", async () => {
    getPatternStats.mockResolvedValue(report({ rows: [], hits: 0 }));
    render(<PatternStatsPanel interval="1h" />);

    expect(await screen.findByText(/No candlestick patterns/)).toBeInTheDocument();
  });

  it("shows a load error", async () => {
    getPatternStats.mockRejectedValue(new Error("boom"));
    render(<PatternStatsPanel interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });
});

describe("pattern stats helpers", () => {
  it("formats edges with a sign and dashes missing samples", () => {
    expect(edgeText(row(), 3)).toBe("+0.50%");
    expect(edgeText(row(), 5)).toBe("-0.10%");
    expect(edgeText(row({ horizons: [] }), 1)).toBe("—");
  });

  it("formats the 3-bar win rate", () => {
    expect(winRateText(row())).toBe("67%");
    expect(winRateText(row({ horizons: [] }))).toBe("—");
  });
});
