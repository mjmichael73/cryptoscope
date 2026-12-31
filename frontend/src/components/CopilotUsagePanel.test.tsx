import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CopilotUsagePanel from "./CopilotUsagePanel";
import type { CopilotUsage } from "../types";

const { getCopilotUsage } = vi.hoisted(() => ({ getCopilotUsage: vi.fn() }));
vi.mock("../api/client", () => ({ client: { getCopilotUsage } }));

function fixture(overrides: Partial<CopilotUsage> = {}): CopilotUsage {
  const daily = Array.from({ length: 7 }, (_, i) => ({
    day: `2027-01-${String(i + 1).padStart(2, "0")}`,
    tokens: i === 6 ? 1234 : 100 * (i + 1),
    cost_usd: i === 6 ? 0.00123 : 0.0002 * (i + 1),
  }));
  return {
    days: 7,
    start_day: "2026-12-26",
    end_day: "2027-01-01",
    daily,
    total_tokens: 12340,
    total_cost_usd: 0.01234,
    active_days: 7,
    today_tokens: 1234,
    today_cost_usd: 0.00123,
    token_limit: 200000,
    cost_limit_usd: 5,
    tokens_remaining: 198766,
    cost_remaining_usd: 4.99877,
    ...overrides,
  };
}

describe("CopilotUsagePanel", () => {
  beforeEach(() => {
    getCopilotUsage.mockReset();
  });

  it("renders totals, budget, bars, and the daily table", async () => {
    getCopilotUsage.mockResolvedValue(fixture());
    render(<CopilotUsagePanel />);

    expect(await screen.findByRole("dialog", { name: "Copilot usage" })).toBeInTheDocument();
    expect(screen.getByTestId("usage-total-tokens")).toHaveTextContent("12,340");
    expect(screen.getByTestId("usage-total-cost")).toHaveTextContent("$0.0123");
    expect(screen.getByTestId("usage-today-tokens")).toHaveTextContent("1,234");
    expect(screen.getByText("198,766 tokens remaining today")).toBeInTheDocument();
    expect(screen.getAllByTestId("usage-bar")).toHaveLength(7);
    expect(screen.getByText("2027-01-07")).toBeInTheDocument();
  });

  it("switches range and closes", async () => {
    getCopilotUsage.mockResolvedValue(fixture());
    const onClose = vi.fn();
    render(<CopilotUsagePanel onClose={onClose} />);
    await screen.findByRole("dialog");

    await userEvent.click(screen.getByRole("button", { name: "7d" }));
    await waitFor(() => expect(getCopilotUsage).toHaveBeenLastCalledWith(7));

    await userEvent.click(screen.getByRole("button", { name: "Close usage" }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("shows an error alert when the read fails", async () => {
    getCopilotUsage.mockRejectedValue(new Error("usage unavailable"));
    render(<CopilotUsagePanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("usage unavailable");
  });
});
