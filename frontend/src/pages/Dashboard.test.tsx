import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ScreenerRow } from "../types";
import Dashboard from "./Dashboard";

const {
  listSymbols,
  listAlertRules,
  listTriggers,
  getScreener,
  getCandles,
  createStreamToken,
  listDashboardLayouts,
  createDashboardLayout,
  deleteDashboardLayout,
} = vi.hoisted(() => ({
  listSymbols: vi.fn(),
  listAlertRules: vi.fn(),
  listTriggers: vi.fn(),
  getScreener: vi.fn(),
  getCandles: vi.fn(),
  createStreamToken: vi.fn(),
  listDashboardLayouts: vi.fn(),
  createDashboardLayout: vi.fn(),
  deleteDashboardLayout: vi.fn(),
}));

vi.mock("../api/client", () => ({
  client: {
    listSymbols,
    listAlertRules,
    listTriggers,
    getScreener,
    getCandles,
    createStreamToken,
    listDashboardLayouts,
    createDashboardLayout,
    deleteDashboardLayout,
  },
}));

class FakeEventSource extends EventTarget {
  static instances: FakeEventSource[] = [];
  onerror: ((event: Event) => void) | null = null;
  constructor(readonly url: string) {
    super();
    FakeEventSource.instances.push(this);
  }
  close() {}
  candle(payload: unknown) {
    this.dispatchEvent(new MessageEvent("candle", { data: JSON.stringify(payload) }));
  }
}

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
    sparkline: [100, 110],
    ...overrides,
  };
}

const candle = (symbol: string, openTimeMs: number, close: number) => ({
  symbol,
  interval: "1h",
  open_time_ms: openTimeMs,
  open: close,
  high: close,
  low: close,
  close,
  volume: 1,
});

const flush = async () => {
  await act(async () => {
    await Promise.resolve();
  });
};

beforeEach(() => {
  FakeEventSource.instances = [];
  vi.stubGlobal("EventSource", FakeEventSource);
  listSymbols.mockResolvedValue({ symbols: ["BTCUSDT", "ETHUSDT"] });
  listAlertRules.mockResolvedValue([]);
  listTriggers.mockResolvedValue([]);
  getCandles.mockResolvedValue({ candles: [] });
  createStreamToken.mockResolvedValue({ token: "stream-token", expires_in: 60 });
  listDashboardLayouts.mockResolvedValue([]);
  createDashboardLayout.mockResolvedValue({ id: "layout-1" });
  deleteDashboardLayout.mockResolvedValue(undefined);
  getScreener.mockResolvedValue({
    interval: "1h",
    sigma: 2,
    from_ms: 0,
    to_ms: 1,
    rows: [
      row({ symbol: "BTCUSDT", sparkline: [100, 110] }),
      row({ symbol: "ETHUSDT", close: 10, sparkline: [10, 12] }),
    ],
  });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Dashboard live watchlist", () => {
  it("seeds the grid from the screener and streams the same symbol set", async () => {
    render(<Dashboard />);

    expect(await screen.findByText("Live Watchlist")).toBeInTheDocument();
    await flush();
    expect(getScreener).toHaveBeenCalledWith("1h", 7, 2);
    expect(createStreamToken).toHaveBeenCalledWith(["BTCUSDT", "ETHUSDT"], "1h");
    expect(FakeEventSource.instances).toHaveLength(1);

    const grid = within(screen.getByRole("table"));
    expect(grid.getByText("BTCUSDT")).toBeInTheDocument();
    expect(grid.getByText("110.00")).toBeInTheDocument();
    expect(grid.getByText("+10.00%")).toBeInTheDocument();
  });

  it("moves a watchlist row when the stream delivers a new close", async () => {
    render(<Dashboard />);
    await screen.findByText("Live Watchlist");
    await flush();

    act(() => FakeEventSource.instances[0].candle(candle("BTCUSDT", 7_200_000, 121)));

    const grid = within(screen.getByRole("table"));
    expect(grid.getByText("121.00")).toBeInTheDocument();
  });

  it("saves a dashboard layout", async () => {
    const user = userEvent.setup();
    render(<Dashboard />);
    await screen.findByText("Live Watchlist");
    await user.type(screen.getByLabelText("Layout name"), "Morning");
    await user.click(screen.getByRole("button", { name: "Save layout" }));
    expect(createDashboardLayout).toHaveBeenCalled();
    expect(createDashboardLayout.mock.calls[0][0]).toMatchObject({ name: "Morning", interval: "1h" });
  });
});
