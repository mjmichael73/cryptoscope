import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import MarketTreemap from "./MarketTreemap";
import type { VolumeLeadersResult } from "../types";

const { getVolumeLeaders } = vi.hoisted(() => ({ getVolumeLeaders: vi.fn() }));
vi.mock("../api/client", () => ({ client: { getVolumeLeaders } }));

function result(): VolumeLeadersResult {
  return {
    interval: "1h",
    lookback_days: 1,
    from_ms: 1,
    to_ms: 2,
    rows: [
      { symbol: "BTCUSDT", close: 60000, volume: 5000, buy_volume: 3000, change_pct: 2.5 },
      { symbol: "ETHUSDT", close: 3500, volume: 3000, buy_volume: 1800, change_pct: -1.2 },
      { symbol: "SOLUSDT", close: 150, volume: 1500, buy_volume: 900, change_pct: 6.1 },
      { symbol: "XRPUSDT", close: 0.6, volume: 800, buy_volume: 400, change_pct: -3.4 },
      { symbol: "DOGEUSDT", close: 0.1, volume: 400, buy_volume: 210, change_pct: 0.8 },
      { symbol: "ADAUSDT", close: 0.4, volume: 200, buy_volume: 90, change_pct: -0.4 },
    ],
  };
}

describe("MarketTreemap", () => {
  beforeEach(() => {
    getVolumeLeaders.mockReset();
  });

  it("renders tiles and updates the detail strip when a tile is clicked", async () => {
    getVolumeLeaders.mockResolvedValue(result());
    render(<MarketTreemap />);

    expect(await screen.findByRole("heading", { name: "Market map" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /BTCUSDT/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /ETHUSDT/ })).toBeInTheDocument();

    // Default selection is the largest tile.
    expect(screen.getByTestId("treemap-detail")).toHaveTextContent("60000.00");

    await userEvent.click(screen.getByRole("button", { name: /ETHUSDT/ }));
    expect(screen.getByTestId("treemap-detail")).toHaveTextContent("3500.00");
    expect(screen.getByTestId("treemap-detail")).toHaveTextContent("-1.20%");
  });

  it("renders nothing when the read fails or is empty", async () => {
    getVolumeLeaders.mockRejectedValue(new Error("boom"));
    const { container } = render(<MarketTreemap />);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
});
