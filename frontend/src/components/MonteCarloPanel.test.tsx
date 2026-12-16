import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import MonteCarloPanel, { probabilityTone } from "./MonteCarloPanel";
import type { MonteCarloReport } from "../types";

const { getMonteCarlo } = vi.hoisted(() => ({ getMonteCarlo: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getMonteCarlo } }));

function report(overrides: Partial<MonteCarloReport> = {}): MonteCarloReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    start_price: 100,
    returns_sampled: 120,
    horizon: 20,
    paths: 200,
    seed: 7,
    steps: [
      { step: 1, p5: 98, p25: 99, p50: 100, p75: 101, p95: 102 },
      { step: 2, p5: 96, p25: 98, p50: 100.5, p75: 103, p95: 105 },
    ],
    terminal: {
      p5: 96,
      p25: 98,
      p50: 100.5,
      p75: 103,
      p95: 105,
      prob_gain_pct: 58.4,
      prob_gain_5_pct: 22.1,
      prob_loss_5_pct: 15.3,
      median_max_drawdown_pct: 3.25,
    },
    ...overrides,
  };
}

beforeEach(() => {
  getMonteCarlo.mockReset().mockResolvedValue(report());
});

describe("MonteCarloPanel", () => {
  it("reads the series and shows the terminal statistics", async () => {
    render(<MonteCarloPanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByText(/Monte Carlo — BTCUSDT \(1h\)/);
    expect(getMonteCarlo).toHaveBeenCalledWith("BTCUSDT", "1h");
    const stats = screen.getAllByTestId("mc-stat");
    expect(stats).toHaveLength(6);
    expect(stats[1]).toHaveTextContent("Median");
    expect(stats[1]).toHaveTextContent("100.50");
    expect(stats[3]).toHaveTextContent("P(gain)");
    expect(stats[3]).toHaveTextContent("58.4%");
    expect(screen.getByText(/seeded paths/)).toHaveTextContent(
      "median max drawdown is 3.3%",
    );
  });

  it("says so when the history is too short", async () => {
    getMonteCarlo.mockResolvedValue(report({ terminal: null, steps: [] }));
    render(<MonteCarloPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText(/Not enough history/)).toBeInTheDocument();
    expect(screen.queryAllByTestId("mc-stat")).toHaveLength(0);
  });

  it("shows a load error", async () => {
    getMonteCarlo.mockRejectedValue(new Error("boom"));
    render(<MonteCarloPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });
});

describe("probabilityTone", () => {
  it("colours probabilities by which side of a coin flip they are on", () => {
    expect(probabilityTone(60)).toContain("green");
    expect(probabilityTone(40)).toContain("red");
    expect(probabilityTone(50)).toContain("gray");
  });
});
