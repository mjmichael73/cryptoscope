import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import KyleLambdaPanel, { impactLabel } from "./KyleLambdaPanel";
import type { KyleLambdaReport } from "../types";

const { getKyleLambda } = vi.hoisted(() => ({ getKyleLambda: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getKyleLambda } }));

function report(overrides: Partial<KyleLambdaReport> = {}): KyleLambdaReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1_000_000,
    bars: 61,
    returns: 60,
    skipped: 0,
    mean_volume: 100,
    buy_share: 0.55,
    lambda_bps: 2.5,
    intercept_bps: 0.1,
    stderr: 0.5,
    t_stat: 5,
    r_squared: 0.42,
    impact_1sigma_bps: 1.1,
    impact_label: "flow-driven",
    points: [
      { open_time_ms: 60_000, return_bps: 2.5, flow: 1 },
      { open_time_ms: 120_000, return_bps: -1.2, flow: -0.5 },
      { open_time_ms: 180_000, return_bps: 0.4, flow: 0.2 },
    ],
    ...overrides,
  };
}

describe("KyleLambdaPanel", () => {
  beforeEach(() => {
    getKyleLambda.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows the regression", async () => {
    render(<KyleLambdaPanel symbol="BTCUSDT" interval="1h" />);

    expect(getKyleLambda).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("kyle-lambda")).toHaveTextContent("2.50 bps");
    expect(screen.getByTestId("kyle-label")).toHaveTextContent("flow-driven");
    expect(screen.getByTestId("kyle-scatter")).toBeInTheDocument();
    expect(screen.getByText(/buy share 55%/)).toBeInTheDocument();
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<KyleLambdaPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("kyle-lambda");

    rerender(<KyleLambdaPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() =>
      expect(getKyleLambda).toHaveBeenLastCalledWith("ETHUSDT", "1d"),
    );
  });

  it("reports a failed read", async () => {
    getKyleLambda.mockRejectedValue(new Error("boom"));

    render(<KyleLambdaPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("says when there is no flow history", async () => {
    getKyleLambda.mockResolvedValue(report({ returns: 0, points: [] }));

    render(<KyleLambdaPanel symbol="BTCUSDT" interval="1h" />);

    expect(
      await screen.findByText("Not enough flow history in this window."),
    ).toBeInTheDocument();
  });

  it("labels the impact bands", () => {
    expect(impactLabel("flow-driven")).toBe("flow explains returns");
    expect(impactLabel("mixed")).toBe("flow partly explains returns");
    expect(impactLabel("noise-dominated")).toBe("returns are mostly noise");
  });
});
