import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ScreenerRow } from "../types";
import Screener from "./Screener";

const { getScreener, getCorrelation, getDivergences, getDataQuality, getPatternStats, getFundingArbitrage, getMomentumRotation, getBreakouts } =
  vi.hoisted(() => ({
    getScreener: vi.fn(),
    getCorrelation: vi.fn(),
    getDivergences: vi.fn(),
    getDataQuality: vi.fn(),
    getPatternStats: vi.fn(),
    getFundingArbitrage: vi.fn(),
    getMomentumRotation: vi.fn(),
    getBreakouts: vi.fn(),
  }));

vi.mock("../api/client", () => ({
  client: {
    getScreener,
    getCorrelation,
    getDivergences,
    getDataQuality,
    getPatternStats,
    getFundingArbitrage,
    getMomentumRotation,
    getBreakouts,
  },
}));

function row(overrides: Partial<ScreenerRow>): ScreenerRow {
  return {
    symbol: "BTCUSDT",
    close: 100,
    return_1h_pct: 0.5,
    return_24h_pct: 2.5,
    return_7d_pct: 5,
    rsi: 55,
    atr_pct: 1.2,
    volume_zscore: 0.4,
    return_24h_zscore: 0.3,
    anomalies: [],
    sparkline: [1, 2, 3],
    ...overrides,
  };
}

const btc = row({ symbol: "BTCUSDT", rsi: 70, return_24h_pct: 2.5 });
const eth = row({
  symbol: "ETHUSDT",
  close: 2500,
  rsi: 30,
  return_24h_pct: -1.5,
  anomalies: ["volume"],
});

function snapshot(rows: ScreenerRow[]) {
  return { interval: "1h", sigma: 2, from_ms: 0, to_ms: 1, rows };
}

function bodyRows() {
  return screen.getAllByRole("row").slice(1);
}

beforeEach(() => {
  getScreener.mockReset().mockResolvedValue(snapshot([btc, eth]));
  getCorrelation.mockReset().mockResolvedValue({
    interval: "1h",
    from_ms: 0,
    to_ms: 1,
    benchmark: "BTCUSDT",
    min_bars: 20,
    symbols: [],
    pairs: [],
    relative_strength: [],
  });
  getDivergences.mockReset().mockResolvedValue({
    interval: "1h",
    from_ms: 0,
    to_ms: 1,
    scanned: 0,
    bullish: 0,
    bearish: 0,
    rows: [],
  });
  getDataQuality.mockReset().mockResolvedValue({
    interval: "1h",
    from_ms: 0,
    to_ms: 1,
    step_ms: 3_600_000,
    symbols: 0,
    healthy: 0,
    degraded: 0,
    stale: 0,
    empty: 0,
    total_bars: 0,
    total_missing: 0,
    rows: [],
    worst: [],
  });
  getPatternStats.mockReset().mockResolvedValue({
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1,
    bars: 0,
    hits: 0,
    horizons: [1, 3, 5],
    rows: [],
  });
  getFundingArbitrage.mockReset().mockResolvedValue([]);
  getMomentumRotation.mockReset().mockResolvedValue({
    interval: "1h",
    from_ms: 0,
    to_ms: 1,
    rows: [
      {
        symbol: "SOLUSDT",
        return_1h_pct: 1.2,
        return_24h_pct: 3.75,
        return_7d_pct: null,
        score: 0.6,
        rank: 1,
        horizons: ["1h", "24h"],
        bars: 25,
        latest_close: 100,
        latest_time_ms: 1,
      },
    ],
  });
  getBreakouts.mockReset().mockResolvedValue({
    interval: "1h",
    lookback: 20,
    from_ms: 0,
    to_ms: 1,
    rows: [],
  });
});

describe("Screener page", () => {
  it("loads every symbol from one request and shows anomaly badges", async () => {
    render(<Screener />);

    expect(await screen.findByText("BTCUSDT")).toBeInTheDocument();
    expect(getScreener).toHaveBeenCalledTimes(1);
    expect(getScreener).toHaveBeenCalledWith("1h", 7, 2);

    expect(screen.getByText("2 of 2 symbols · 7-day window")).toBeInTheDocument();
    expect(screen.getByText("+2.50%")).toBeInTheDocument();
    expect(screen.getByText("-1.50%")).toBeInTheDocument();
    expect(screen.getByText("Volume σ")).toBeInTheDocument();
    // ATR % for the first row.
    expect(within(bodyRows()[0]).getByText("1.20")).toBeInTheDocument();
  });

  it("filters rows by symbol without another request", async () => {
    const user = userEvent.setup();
    render(<Screener />);
    await screen.findByText("BTCUSDT");

    await user.type(screen.getByLabelText("Filter"), "eth");

    await waitFor(() => expect(screen.queryByText("BTCUSDT")).not.toBeInTheDocument());
    expect(screen.getByText("ETHUSDT")).toBeInTheDocument();
    expect(getScreener).toHaveBeenCalledTimes(1);
  });

  it("re-sorts the loaded rows locally", async () => {
    const user = userEvent.setup();
    render(<Screener />);
    await screen.findByText("BTCUSDT");

    await user.selectOptions(screen.getByLabelText("Sort by"), "rsi");

    // Descending by default: the highest RSI leads.
    expect(within(bodyRows()[0]).getByText("BTCUSDT")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Sort ascending" }));
    expect(within(bodyRows()[0]).getByText("ETHUSDT")).toBeInTheDocument();
  });

  it("re-reads with a changed anomaly threshold", async () => {
    render(<Screener />);
    await screen.findByText("BTCUSDT");

    const threshold = screen.getByLabelText("Anomaly threshold (σ)");
    fireEvent.change(threshold, { target: { value: "3" } });

    await waitFor(() =>
      expect(getScreener).toHaveBeenLastCalledWith("1h", 7, 3),
    );
  });

  it("shows a message when a filter matches nothing", async () => {
    const user = userEvent.setup();
    render(<Screener />);
    await screen.findByText("BTCUSDT");

    await user.type(screen.getByLabelText("Filter"), "SOL");

    expect(
      await screen.findByText("No symbols match this filter in the current window."),
    ).toBeInTheDocument();
  });

  it("renders the momentum rotation heatmap", async () => {
    render(<Screener />);
    expect(await screen.findByText("Momentum rotation")).toBeInTheDocument();
    expect(getMomentumRotation).toHaveBeenCalledWith("1h");
    expect(screen.getByText("Score (%/h)")).toBeInTheDocument();
    expect(screen.getByText("0.6000")).toBeInTheDocument();
  });
});
