import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import GarchPanel, { persistenceLabel } from "./GarchPanel";
import type { GarchReport } from "../types";

const { getGarch } = vi.hoisted(() => ({ getGarch: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getGarch } }));

function report(overrides: Partial<GarchReport> = {}): GarchReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1_000_000,
    bars: 401,
    returns: 400,
    horizon: 10,
    omega: 0.02,
    alpha: 0.1,
    beta: 0.8,
    persistence: 0.9,
    log_likelihood: -812.4,
    long_run_vol: 45,
    latest_vol: 90,
    realized_vol: 45,
    forecast: [84, 78, 72, 68, 64, 60, 57, 54, 52, 50],
    terminal_vol: 50,
    ...overrides,
  };
}

describe("GarchPanel", () => {
  beforeEach(() => {
    getGarch.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows the fit", async () => {
    render(<GarchPanel symbol="BTCUSDT" interval="1h" />);

    expect(getGarch).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("garch-persistence")).toHaveTextContent("0.90");
    expect(screen.getByTestId("garch-forecast")).toBeInTheDocument();
    expect(screen.getByText(/90\.00%/)).toBeInTheDocument();
    expect(screen.getByText(/50\.00% in 10 bars/)).toBeInTheDocument();
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<GarchPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("garch-persistence");

    rerender(<GarchPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() => expect(getGarch).toHaveBeenLastCalledWith("ETHUSDT", "1d"));
  });

  it("reports a failed read", async () => {
    getGarch.mockRejectedValue(new Error("boom"));

    render(<GarchPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("labels persistence bands", () => {
    expect(persistenceLabel(0.95)).toBe("sticky");
    expect(persistenceLabel(0.7)).toBe("moderate");
    expect(persistenceLabel(0.2)).toBe("fast-decaying");
  });
});
