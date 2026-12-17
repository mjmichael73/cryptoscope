import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ChartTypesPanel from "./ChartTypesPanel";
import type { ChartTypesReport } from "../types";

const { getChartTypes } = vi.hoisted(() => ({ getChartTypes: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getChartTypes } }));

function report(overrides: Partial<ChartTypesReport> = {}): ChartTypesReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    kind: "renko",
    source_bars: 100,
    output_bars: 4,
    truncated: false,
    brick_size: 1.5,
    reversal_size: null,
    bars: [
      { open_time_ms: 3_600_000, open: 100, high: 101.5, low: 100, close: 101.5, direction: "up" },
      { open_time_ms: 7_200_000, open: 101.5, high: 101.5, low: 100, close: 100, direction: "down" },
    ],
    ...overrides,
  };
}

describe("ChartTypesPanel", () => {
  beforeEach(() => {
    getChartTypes.mockReset().mockResolvedValue(report());
  });

  it("reads the default form and renders the transformed rows", async () => {
    render(<ChartTypesPanel symbol="BTCUSDT" interval="1h" />);

    expect(getChartTypes).toHaveBeenCalledWith("BTCUSDT", "1h", "heikin-ashi");
    expect(await screen.findAllByTestId("chart-types-row")).toHaveLength(2);
    expect(screen.getByTestId("chart-types-size")).toHaveTextContent("step 1.50");
  });

  it("re-reads when the form changes", async () => {
    render(<ChartTypesPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findAllByTestId("chart-types-row");

    fireEvent.change(screen.getByLabelText("Chart form"), {
      target: { value: "kagi" },
    });

    await waitFor(() =>
      expect(getChartTypes).toHaveBeenLastCalledWith("BTCUSDT", "1h", "kagi"),
    );
  });

  it("notes truncation and an empty output", async () => {
    getChartTypes.mockResolvedValue(
      report({ truncated: true, output_bars: 0, bars: [] }),
    );

    render(<ChartTypesPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByTestId("chart-types-truncated")).toBeInTheDocument();
    expect(
      screen.getByText("No transformed bars in this window."),
    ).toBeInTheDocument();
  });

  it("reports a failed read", async () => {
    getChartTypes.mockRejectedValue(new Error("boom"));

    render(<ChartTypesPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });
});
