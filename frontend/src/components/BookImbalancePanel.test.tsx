import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import BookImbalancePanel, { pressureLabel, pressureTone } from "./BookImbalancePanel";
import type { BookImbalanceReport } from "../types";

const { getBookImbalance } = vi.hoisted(() => ({ getBookImbalance: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getBookImbalance } }));

function report(overrides: Partial<BookImbalanceReport> = {}): BookImbalanceReport {
  return {
    symbol: "BTCUSDT",
    snapshots: 3,
    skipped: 1,
    sources: ["binance"],
    mean_imbalance: 0.45,
    median_imbalance: 0.4,
    latest_imbalance: 0.6,
    trend: 0.2,
    pressure: "buyers",
    mean_spread_bps: 2.5,
    latest_spread_bps: 2.1,
    mid_drift_bps: 4.2,
    best_bid_size: 5,
    best_ask_size: 2,
    points: [
      {
        ts_ms: 1_000,
        imbalance: 0.2,
        spread_bps: 3,
        mid: 100.5,
        best_bid_size: 4,
        best_ask_size: 2,
      },
      {
        ts_ms: 2_000,
        imbalance: 0.4,
        spread_bps: 2.5,
        mid: 100.8,
        best_bid_size: 5,
        best_ask_size: 2,
      },
      {
        ts_ms: 3_000,
        imbalance: 0.6,
        spread_bps: 2.1,
        mid: 101,
        best_bid_size: 5,
        best_ask_size: 2,
      },
    ],
    ...overrides,
  };
}

describe("BookImbalancePanel", () => {
  beforeEach(() => {
    getBookImbalance.mockReset().mockResolvedValue(report());
  });

  it("reads the book and summarizes the pressure", async () => {
    render(<BookImbalancePanel symbol="BTCUSDT" />);

    expect(getBookImbalance).toHaveBeenCalledWith("BTCUSDT");
    expect(await screen.findByTestId("imbalance-pressure")).toHaveTextContent(
      "Buyers",
    );
    expect(screen.getByTestId("imbalance-series")).toBeInTheDocument();
    expect(screen.getByText(/mean \+0\.45/)).toBeInTheDocument();
    expect(screen.getByText(/spread 2\.50 bps/)).toBeInTheDocument();
  });

  it("shows the empty state when no snapshots are stored", async () => {
    getBookImbalance.mockResolvedValue(
      report({ snapshots: 0, points: [], pressure: "balanced" }),
    );

    render(<BookImbalancePanel symbol="BTCUSDT" />);

    expect(
      await screen.findByText("No depth snapshots in this window."),
    ).toBeInTheDocument();
  });

  it("re-reads when the symbol changes", async () => {
    const { rerender } = render(<BookImbalancePanel symbol="BTCUSDT" />);
    await screen.findByTestId("imbalance-pressure");

    rerender(<BookImbalancePanel symbol="ETHUSDT" />);

    await waitFor(() =>
      expect(getBookImbalance).toHaveBeenLastCalledWith("ETHUSDT"),
    );
  });

  it("reports a failed read", async () => {
    getBookImbalance.mockRejectedValue(new Error("boom"));

    render(<BookImbalancePanel symbol="BTCUSDT" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("labels and tones the pressure", () => {
    expect(pressureLabel("buyers")).toBe("Buyers");
    expect(pressureLabel("sellers")).toBe("Sellers");
    expect(pressureLabel("balanced")).toBe("Balanced");
    expect(pressureTone("buyers")).toContain("green");
    expect(pressureTone("sellers")).toContain("red");
    expect(pressureTone("balanced")).toContain("gray");
  });
});
