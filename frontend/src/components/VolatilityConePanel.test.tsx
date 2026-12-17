import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import VolatilityConePanel, { labelColor } from "./VolatilityConePanel";
import type { VolatilityConeReport } from "../types";

const { getVolatilityCone } = vi.hoisted(() => ({ getVolatilityCone: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getVolatilityCone } }));

function report(overrides: Partial<VolatilityConeReport> = {}): VolatilityConeReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    bars: 400,
    returns: 399,
    horizons: [5, 20],
    rows: [
      {
        horizon: 5,
        samples: 395,
        current_vol_pct: 42.5,
        percentile: 12,
        min_vol_pct: 20,
        median_vol_pct: 50,
        max_vol_pct: 90,
        expected_move_pct: 1.2,
        label: "calm",
      },
      {
        horizon: 20,
        samples: 380,
        current_vol_pct: 88.0,
        percentile: 97,
        min_vol_pct: 25,
        median_vol_pct: 55,
        max_vol_pct: 85,
        expected_move_pct: 3.4,
        label: "extreme",
      },
    ],
    ...overrides,
  };
}

describe("VolatilityConePanel", () => {
  beforeEach(() => {
    getVolatilityCone.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows one row per horizon", async () => {
    render(<VolatilityConePanel symbol="BTCUSDT" interval="1h" />);

    expect(getVolatilityCone).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findAllByTestId("cone-row")).toHaveLength(2);
    expect(screen.getAllByTestId("cone-percentile-bar")).toHaveLength(2);
    expect(screen.getByText("97")).toBeInTheDocument();
    expect(screen.getByText("3.4%")).toBeInTheDocument();
  });

  it("renders an unranked row without a bar", async () => {
    getVolatilityCone.mockResolvedValue(
      report({
        rows: [
          {
            horizon: 40,
            samples: 0,
            current_vol_pct: null,
            percentile: null,
            min_vol_pct: null,
            median_vol_pct: null,
            max_vol_pct: null,
            expected_move_pct: null,
            label: "insufficient",
          },
        ],
      }),
    );

    render(<VolatilityConePanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByText("not ranked")).toBeInTheDocument();
    expect(screen.queryByTestId("cone-percentile-bar")).not.toBeInTheDocument();
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<VolatilityConePanel symbol="BTCUSDT" interval="1h" />);
    await screen.findAllByTestId("cone-row");

    rerender(<VolatilityConePanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() =>
      expect(getVolatilityCone).toHaveBeenLastCalledWith("ETHUSDT", "1d"),
    );
  });

  it("reports a failed read", async () => {
    getVolatilityCone.mockRejectedValue(new Error("boom"));

    render(<VolatilityConePanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("tones each label distinctly", () => {
    expect(labelColor("calm")).toContain("green");
    expect(labelColor("normal")).toContain("sky");
    expect(labelColor("elevated")).toContain("amber");
    expect(labelColor("extreme")).toContain("red");
    expect(labelColor("insufficient")).toContain("gray");
  });
});
