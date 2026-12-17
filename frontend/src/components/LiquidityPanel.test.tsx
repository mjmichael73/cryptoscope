import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import LiquidityPanel, { gradeColor } from "./LiquidityPanel";
import type { LiquidityReport } from "../types";

const { getLiquidity } = vi.hoisted(() => ({ getLiquidity: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getLiquidity } }));

function report(overrides: Partial<LiquidityReport> = {}): LiquidityReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    bars: 100,
    samples: 99,
    mean_bps: 6.2,
    median_bps: 5.1,
    p25_bps: 3.4,
    p75_bps: 8.8,
    roll_bps: 4.0,
    grade: "tight",
    points: [
      { open_time_ms: 1_000, corwin_schultz_bps: 4.2 },
      { open_time_ms: 2_000, corwin_schultz_bps: 5.1 },
    ],
    ...overrides,
  };
}

describe("LiquidityPanel", () => {
  beforeEach(() => {
    getLiquidity.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows the grade", async () => {
    render(<LiquidityPanel symbol="BTCUSDT" interval="1h" />);

    expect(getLiquidity).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("liquidity-grade")).toHaveTextContent("Tight");
    expect(screen.getByTestId("liquidity-median")).toHaveTextContent("median 5.1 bps");
    expect(screen.getByTestId("liquidity-roll")).toHaveTextContent("4.0 bps");
  });

  it("renders a missing Roll estimate as a dash", async () => {
    getLiquidity.mockResolvedValue(report({ roll_bps: null, points: [] }));

    render(<LiquidityPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByTestId("liquidity-roll")).toHaveTextContent("—");
  });

  it("shows the unknown state when there is no spread information", async () => {
    getLiquidity.mockResolvedValue(
      report({
        samples: 0,
        mean_bps: null,
        median_bps: null,
        p25_bps: null,
        p75_bps: null,
        roll_bps: null,
        grade: "unknown",
        points: [],
      }),
    );

    render(<LiquidityPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByTestId("liquidity-grade")).toHaveTextContent("Unknown");
    expect(screen.getByTestId("liquidity-median")).toHaveTextContent("median —");
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<LiquidityPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("liquidity-grade");

    rerender(<LiquidityPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() => expect(getLiquidity).toHaveBeenLastCalledWith("ETHUSDT", "1d"));
  });

  it("reports a failed read", async () => {
    getLiquidity.mockRejectedValue(new Error("boom"));

    render(<LiquidityPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("tones each grade distinctly", () => {
    expect(gradeColor("tight")).toContain("green");
    expect(gradeColor("normal")).toContain("sky");
    expect(gradeColor("wide")).toContain("red");
    expect(gradeColor("unknown")).toContain("gray");
  });
});
