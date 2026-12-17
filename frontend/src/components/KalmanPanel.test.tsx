import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import KalmanPanel, { trendLabel, trendTone } from "./KalmanPanel";
import type { KalmanReport } from "../types";

const { getKalman } = vi.hoisted(() => ({ getKalman: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getKalman } }));

function report(overrides: Partial<KalmanReport> = {}): KalmanReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 200,
    bars: 3,
    responsiveness: 1,
    measurement_std: 0.5,
    process_noise: 0.0025,
    final_level: 102,
    final_slope: 1,
    final_slope_pct: 0.98,
    slope_std: 0.2,
    trend: "up",
    up_bars: 2,
    down_bars: 0,
    flat_bars: 1,
    points: [
      { open_time_ms: 0, level: 100, slope: 0.5, sigma: 0.6, trend: "flat" },
      { open_time_ms: 100, level: 101, slope: 0.8, sigma: 0.5, trend: "up" },
      { open_time_ms: 200, level: 102, slope: 1, sigma: 0.4, trend: "up" },
    ],
    ...overrides,
  };
}

describe("KalmanPanel", () => {
  beforeEach(() => {
    getKalman.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and summarizes the filter", async () => {
    render(<KalmanPanel symbol="BTCUSDT" interval="1h" />);

    expect(getKalman).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("kalman-trend")).toHaveTextContent("Uptrend");
    expect(screen.getByTestId("kalman-band")).toBeInTheDocument();
    expect(screen.getByTestId("kalman-level")).toBeInTheDocument();
    expect(screen.getByText(/\+0\.98% per bar/)).toBeInTheDocument();
    expect(screen.getByText(/2 up · 0 down · 1 flat/)).toBeInTheDocument();
  });

  it("shows the empty state when the window has no bars", async () => {
    getKalman.mockResolvedValue(report({ bars: 0, points: [] }));

    render(<KalmanPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText("No bars in this window.")).toBeInTheDocument();
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<KalmanPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("kalman-trend");

    rerender(<KalmanPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() => expect(getKalman).toHaveBeenLastCalledWith("ETHUSDT", "1d"));
  });

  it("reports a failed read", async () => {
    getKalman.mockRejectedValue(new Error("boom"));

    render(<KalmanPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("labels and tones the trend", () => {
    expect(trendLabel("up")).toBe("Uptrend");
    expect(trendLabel("down")).toBe("Downtrend");
    expect(trendLabel("flat")).toBe("Flat");
    expect(trendTone("up")).toContain("green");
    expect(trendTone("down")).toContain("red");
    expect(trendTone("flat")).toContain("gray");
  });
});
