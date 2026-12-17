import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HalfLifePanel, { labelText } from "./HalfLifePanel";
import type { HalfLifeReport } from "../types";

const { getHalfLife } = vi.hoisted(() => ({ getHalfLife: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getHalfLife } }));

function report(overrides: Partial<HalfLifeReport> = {}): HalfLifeReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1_000_000,
    bars: 201,
    prices: 200,
    skipped: 0,
    phi: 0.91,
    theta: 0.09,
    half_life: 7.4,
    long_run_price: 100,
    sigma: 0.01,
    stationary_sigma: 0.05,
    z_score: 1.5,
    band_lower: 90,
    band_upper: 110,
    label: "mean_reverting",
    points: [
      { open_time_ms: 60_000, z_score: 0.5 },
      { open_time_ms: 120_000, z_score: -1.2 },
      { open_time_ms: 180_000, z_score: 1.5 },
    ],
    ...overrides,
  };
}

describe("HalfLifePanel", () => {
  beforeEach(() => {
    getHalfLife.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows the fit", async () => {
    render(<HalfLifePanel symbol="BTCUSDT" interval="1h" />);

    expect(getHalfLife).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("half-life-value")).toHaveTextContent("7.4 bars");
    expect(screen.getByTestId("half-life-label")).toHaveTextContent("mean_reverting");
    expect(screen.getByTestId("half-life-series")).toBeInTheDocument();
    expect(screen.getByText(/φ 0\.910/)).toBeInTheDocument();
  });

  it("shows n/a when the window does not revert", async () => {
    getHalfLife.mockResolvedValue(report({ half_life: null, label: "random_walk" }));

    render(<HalfLifePanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByTestId("half-life-value")).toHaveTextContent("n/a");
    expect(screen.getByTestId("half-life-label")).toHaveTextContent("random_walk");
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<HalfLifePanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("half-life-value");

    rerender(<HalfLifePanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() =>
      expect(getHalfLife).toHaveBeenLastCalledWith("ETHUSDT", "1d"),
    );
  });

  it("reports a failed read", async () => {
    getHalfLife.mockRejectedValue(new Error("boom"));

    render(<HalfLifePanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("labels the reversion bands", () => {
    expect(labelText("mean_reverting")).toBe("pulls to the mean");
    expect(labelText("random_walk")).toBe("no reliable pull");
    expect(labelText("trending")).toBe("trends away");
  });
});
