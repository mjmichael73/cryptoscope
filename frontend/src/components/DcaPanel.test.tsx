import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import DcaPanel from "./DcaPanel";
import type { DcaSimulation } from "../types";

const { simulateDca } = vi.hoisted(() => ({ simulateDca: vi.fn() }));
vi.mock("../api/client", () => ({ client: { simulateDca } }));

function fixture(overrides: Partial<DcaSimulation> = {}): DcaSimulation {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 3 * 3_600_000,
    investment_usd: 100,
    every_bars: 2,
    fee_bps: 0,
    contributions: 2,
    total_invested_usd: 200,
    total_fees_usd: 0,
    units: 1 + 100 / 120,
    average_cost: 200 / (1 + 100 / 120),
    final_price: 130,
    final_ts_ms: 3 * 3_600_000,
    final_value_usd: (1 + 100 / 120) * 130,
    return_usd: (1 + 100 / 120) * 130 - 200,
    return_pct: 19.1667,
    lump_sum: {
      invested_usd: 200,
      fee_usd: 0,
      units: 2,
      entry_price: 100,
      average_cost: 100,
      final_value_usd: 260,
      return_usd: 60,
      return_pct: 30,
    },
    buys: [
      { index: 0, ts_ms: 0, price: 100, investment_usd: 100, fee_usd: 0, units: 1, cumulative_units: 1, cumulative_invested_usd: 100 },
      { index: 2, ts_ms: 2 * 3_600_000, price: 120, investment_usd: 100, fee_usd: 0, units: 100 / 120, cumulative_units: 1 + 100 / 120, cumulative_invested_usd: 200 },
    ],
    curve: [
      { ts_ms: 0, invested_usd: 100, value_usd: 100 },
      { ts_ms: 2 * 3_600_000, invested_usd: 200, value_usd: 220 },
      { ts_ms: 3 * 3_600_000, invested_usd: 200, value_usd: (1 + 100 / 120) * 130 },
    ],
    ...overrides,
  };
}

describe("DcaPanel", () => {
  beforeEach(() => {
    simulateDca.mockReset();
  });

  it("runs the simulation and compares DCA with the lump sum", async () => {
    simulateDca.mockResolvedValue(fixture());
    render(<DcaPanel />);

    await userEvent.click(screen.getByRole("button", { name: "Run simulation" }));

    expect(simulateDca).toHaveBeenCalledWith(
      expect.objectContaining({ symbol: "BTCUSDT", investment_usd: 100, every_bars: 24 }),
    );
    expect(await screen.findByTestId("dca-return")).toHaveTextContent("+19.17%");
    expect(screen.getByTestId("dca-lump-return")).toHaveTextContent("+30.00%");
    expect(screen.getByTestId("dca-verdict")).toHaveTextContent(/Lump sum leads by 10\.83/);
    // Second contribution price in the ledger.
    expect(screen.getByText("120.0000")).toBeInTheDocument();
    expect(screen.getByText("Contributions")).toBeInTheDocument();
  });

  it("shows server validation errors", async () => {
    simulateDca.mockRejectedValue(new Error("the window needs too many bars"));
    render(<DcaPanel />);

    await userEvent.click(screen.getByRole("button", { name: "Run simulation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("too many bars");
  });
});
