import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CointegrationPanel, { signalLabel, signalTone } from "./CointegrationPanel";
import type { CointegrationReport } from "../types";

const { getCointegration } = vi.hoisted(() => ({ getCointegration: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getCointegration } }));

function report(overrides: Partial<CointegrationReport> = {}): CointegrationReport {
  return {
    symbol: "BTCUSDT",
    symbol_b: "ETHUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1_000_000,
    bars: 200,
    skipped: 4,
    hedge_ratio: 0.5,
    intercept: 3.2,
    adf_stat: -4.1,
    adf_critical_5: -3.34,
    adf_critical_10: -3.04,
    stationary: true,
    half_life: 6.6,
    spread_mean: 0,
    spread_std: 1,
    z_score: 2.4,
    signal: "short-spread",
    ...overrides,
  };
}

describe("CointegrationPanel", () => {
  beforeEach(() => {
    getCointegration.mockReset().mockResolvedValue(report());
  });

  it("scans the pair and shows the fit", async () => {
    render(<CointegrationPanel symbol="BTCUSDT" interval="1h" />);

    expect(getCointegration).toHaveBeenCalledWith("BTCUSDT", "ETHUSDT", "1h");
    expect(await screen.findByTestId("coint-hedge")).toHaveTextContent("0.500");
    expect(screen.getByTestId("coint-signal")).toHaveTextContent("Short spread");
    expect(screen.getByText(/cointegrated/)).toBeInTheDocument();
    expect(screen.getByText(/6\.6 bars/)).toBeInTheDocument();
  });

  it("scans another leg on submit", async () => {
    render(<CointegrationPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("coint-hedge");

    const input = screen.getByLabelText("second leg");
    await userEvent.clear(input);
    await userEvent.type(input, "solusdt");
    await userEvent.click(screen.getByRole("button", { name: "Scan" }));

    await waitFor(() =>
      expect(getCointegration).toHaveBeenLastCalledWith("BTCUSDT", "SOLUSDT", "1h"),
    );
  });

  it("re-scans when the series changes", async () => {
    const { rerender } = render(<CointegrationPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("coint-hedge");

    rerender(<CointegrationPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() =>
      expect(getCointegration).toHaveBeenLastCalledWith("ETHUSDT", "ETHUSDT", "1d"),
    );
  });

  it("reports a failed read", async () => {
    getCointegration.mockRejectedValue(new Error("boom"));

    render(<CointegrationPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("labels and tones the signal", () => {
    expect(signalLabel("long-spread")).toBe("Long spread");
    expect(signalLabel("short-spread")).toBe("Short spread");
    expect(signalLabel("neutral")).toBe("Neutral");
    expect(signalTone("long-spread")).toContain("green");
    expect(signalTone("short-spread")).toContain("red");
    expect(signalTone("neutral")).toContain("gray");
  });
});
