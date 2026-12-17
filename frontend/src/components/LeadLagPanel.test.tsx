import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import LeadLagPanel, { directionLabel } from "./LeadLagPanel";
import type { LeadLagReport } from "../types";

const { getLeadLag } = vi.hoisted(() => ({ getLeadLag: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getLeadLag } }));

function report(overrides: Partial<LeadLagReport> = {}): LeadLagReport {
  return {
    symbol: "BTCUSDT",
    symbol_b: "ETHUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1_000_000,
    returns: 120,
    skipped: 2,
    max_lag: 3,
    best_lag: 3,
    best_corr: 0.82,
    zero_lag_corr: 0.1,
    direction: "symbol leads",
    profile: [
      { lag: -3, correlation: -0.05, pairs: 117 },
      { lag: -2, correlation: 0.02, pairs: 118 },
      { lag: -1, correlation: 0.04, pairs: 119 },
      { lag: 0, correlation: 0.1, pairs: 120 },
      { lag: 1, correlation: 0.3, pairs: 119 },
      { lag: 2, correlation: 0.55, pairs: 118 },
      { lag: 3, correlation: 0.82, pairs: 117 },
    ],
    ...overrides,
  };
}

describe("LeadLagPanel", () => {
  beforeEach(() => {
    getLeadLag.mockReset().mockResolvedValue(report());
  });

  it("scans the pair and shows the verdict", async () => {
    render(<LeadLagPanel symbol="BTCUSDT" interval="1h" />);

    expect(getLeadLag).toHaveBeenCalledWith("BTCUSDT", "ETHUSDT", "1h");
    expect(await screen.findByTestId("leadlag-best")).toHaveTextContent("A leads");
    expect(screen.getByTestId("leadlag-profile")).toBeInTheDocument();
    expect(screen.getByText(/best lag \+3 at 0\.82/)).toBeInTheDocument();
    expect(screen.getByText(/zero-lag 0\.10/)).toBeInTheDocument();
  });

  it("scans another leg on submit", async () => {
    render(<LeadLagPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("leadlag-best");

    const input = screen.getByLabelText("second leg");
    await userEvent.clear(input);
    await userEvent.type(input, "solusdt");
    await userEvent.click(screen.getByRole("button", { name: "Scan" }));

    await waitFor(() =>
      expect(getLeadLag).toHaveBeenLastCalledWith("BTCUSDT", "SOLUSDT", "1h"),
    );
  });

  it("reports a failed read", async () => {
    getLeadLag.mockRejectedValue(new Error("boom"));

    render(<LeadLagPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("labels the direction", () => {
    expect(directionLabel("symbol leads")).toBe("A leads");
    expect(directionLabel("symbol_b leads")).toBe("B leads");
    expect(directionLabel("synchronous")).toBe("Synchronous");
  });
});
