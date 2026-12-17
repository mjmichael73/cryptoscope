import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import VpinPanel, { toxicityLabel } from "./VpinPanel";
import type { VpinReport } from "../types";

const { getVpin } = vi.hoisted(() => ({ getVpin: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getVpin } }));

function report(overrides: Partial<VpinReport> = {}): VpinReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1_000_000,
    bars: 60,
    buckets: 4,
    bucket_volume: 25,
    volume: 100,
    buy_share: 0.6,
    mean_vpin: 0.5,
    latest_vpin: 0.4,
    max_vpin: 0.8,
    toxicity: "toxic",
    points: [
      { index: 0, buy_volume: 20, sell_volume: 5, imbalance: 0.6 },
      { index: 1, buy_volume: 10, sell_volume: 15, imbalance: 0.2 },
      { index: 2, buy_volume: 18, sell_volume: 7, imbalance: 0.44 },
      { index: 3, buy_volume: 12, sell_volume: 13, imbalance: 0.04 },
    ],
    ...overrides,
  };
}

describe("VpinPanel", () => {
  beforeEach(() => {
    getVpin.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows the gauge", async () => {
    render(<VpinPanel symbol="BTCUSDT" interval="1h" />);

    expect(getVpin).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("vpin-mean")).toHaveTextContent("0.500");
    expect(screen.getByTestId("vpin-toxicity")).toHaveTextContent("toxic");
    expect(screen.getByTestId("vpin-series")).toBeInTheDocument();
    expect(screen.getByText(/buy share 60%/)).toBeInTheDocument();
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<VpinPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("vpin-mean");

    rerender(<VpinPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() => expect(getVpin).toHaveBeenLastCalledWith("ETHUSDT", "1d"));
  });

  it("reports a failed read", async () => {
    getVpin.mockRejectedValue(new Error("boom"));

    render(<VpinPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("says when the window has no volume", async () => {
    getVpin.mockResolvedValue(report({ buckets: 0, points: [] }));

    render(<VpinPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText("No volume in this window.")).toBeInTheDocument();
  });

  it("labels toxicity bands", () => {
    expect(toxicityLabel("toxic")).toBe("one-sided flow");
    expect(toxicityLabel("elevated")).toBe("leaning flow");
    expect(toxicityLabel("calm")).toBe("two-sided flow");
  });
});
