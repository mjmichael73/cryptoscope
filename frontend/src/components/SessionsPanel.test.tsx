import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SessionsPanel from "./SessionsPanel";
import type { SessionStats, SessionsReport } from "../types";

const { getSessions } = vi.hoisted(() => ({ getSessions: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getSessions } }));

function row(overrides: Partial<SessionStats> = {}): SessionStats {
  return {
    key: "asia",
    label: "Asia",
    start_hour: 0,
    end_hour: 8,
    bars: 10,
    volume: 100,
    volume_share_pct: 25,
    mean_return_pct: 0.12,
    volatility_pct: 0.4,
    high: 110,
    low: 90,
    range_pct: 22.2,
    vwap: 100.5,
    hit_rate_pct: 60,
    ...overrides,
  };
}

function report(overrides: Partial<SessionsReport> = {}): SessionsReport {
  const asia = row();
  const london = row({
    key: "london",
    label: "London",
    start_hour: 8,
    end_hour: 13,
    volume_share_pct: 50,
    mean_return_pct: -0.3,
    vwap: null,
  });
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    bars: 40,
    returns: 39,
    total_volume: 400,
    sessions: [
      asia,
      london,
      row({ key: "new_york", label: "New York", start_hour: 13, end_hour: 21 }),
      row({ key: "sydney", label: "Sydney", start_hour: 21, end_hour: 24, bars: 0 }),
    ],
    best: asia,
    worst: london,
    ...overrides,
  };
}

beforeEach(() => {
  getSessions.mockReset().mockResolvedValue(report());
});

describe("SessionsPanel", () => {
  it("reads the series and renders one row per session", async () => {
    render(<SessionsPanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByText(/Sessions — BTCUSDT \(1h\)/);
    expect(getSessions).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(screen.getAllByTestId("session-row")).toHaveLength(4);
    expect(screen.getByText("08–13 UTC")).toBeInTheDocument();
  });

  it("marks the best and worst sessions and shows a volume share bar", async () => {
    render(<SessionsPanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByText(/Sessions/);
    expect(screen.getByText("best")).toBeInTheDocument();
    expect(screen.getByText("worst")).toBeInTheDocument();
    const bars = screen.getAllByTestId("session-share-bar");
    expect(bars[1]).toHaveStyle({ width: "50%" });
  });

  it("renders dashes for missing values", async () => {
    render(<SessionsPanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByText(/Sessions/);
    const londonVwap = screen.getAllByTestId("session-row")[1].querySelectorAll("td")[5];
    expect(londonVwap).toHaveTextContent("—");
  });

  it("shows a load error", async () => {
    getSessions.mockRejectedValue(new Error("boom"));
    render(<SessionsPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });
});
