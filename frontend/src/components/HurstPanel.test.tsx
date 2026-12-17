import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HurstPanel, { classificationColor } from "./HurstPanel";
import type { HurstReport } from "../types";

const { getHurst } = vi.hoisted(() => ({ getHurst: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getHurst } }));

function report(overrides: Partial<HurstReport> = {}): HurstReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    bars: 500,
    returns: 499,
    min_lag: 8,
    max_lag: 64,
    hurst: 0.62,
    classification: "trending",
    r_squared: 0.91,
    points: [
      { lag: 8, chunks: 62, mean_rs: 3.1 },
      { lag: 64, chunks: 7, mean_rs: 7.4 },
    ],
    ...overrides,
  };
}

describe("HurstPanel", () => {
  beforeEach(() => {
    getHurst.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows the estimate", async () => {
    render(<HurstPanel symbol="BTCUSDT" interval="1h" />);

    expect(getHurst).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("hurst-estimate")).toHaveTextContent("H = 0.620");
    expect(screen.getByTestId("hurst-classification")).toHaveTextContent(
      "Persistent (trending)",
    );
    expect(screen.getAllByTestId("hurst-point-row")).toHaveLength(2);
  });

  it("shows the no-estimate state without rows", async () => {
    getHurst.mockResolvedValue(
      report({ hurst: null, classification: "insufficient", r_squared: null, points: [] }),
    );

    render(<HurstPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByTestId("hurst-estimate")).toHaveTextContent("H = —");
    expect(screen.getByTestId("hurst-classification")).toHaveTextContent(
      "Not enough data",
    );
    expect(screen.queryByTestId("hurst-point-row")).not.toBeInTheDocument();
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<HurstPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("hurst-estimate");

    rerender(<HurstPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() => expect(getHurst).toHaveBeenLastCalledWith("ETHUSDT", "1d"));
  });

  it("reports a failed read", async () => {
    getHurst.mockRejectedValue(new Error("boom"));

    render(<HurstPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("tones each classification distinctly", () => {
    expect(classificationColor("trending")).toContain("green");
    expect(classificationColor("mean-reverting")).toContain("amber");
    expect(classificationColor("random")).toContain("sky");
    expect(classificationColor("insufficient")).toContain("gray");
  });
});
