import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import EntropyPanel, { entropyLabel, patternName } from "./EntropyPanel";
import type { EntropyReport } from "../types";

const { getEntropy } = vi.hoisted(() => ({ getEntropy: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getEntropy } }));

function report(overrides: Partial<EntropyReport> = {}): EntropyReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1_000_000,
    bars: 103,
    order: 3,
    windows: 100,
    skipped: 0,
    ties: 0,
    entropy: 0.9,
    max_entropy: 1.79,
    normalized: 0.5,
    predictability: 0.5,
    effective_patterns: 2.5,
    dominant_pattern: "012",
    dominant_share: 0.6,
    distribution: [
      { pattern: "012", count: 60, share: 0.6 },
      { pattern: "210", count: 40, share: 0.4 },
    ],
    ...overrides,
  };
}

describe("EntropyPanel", () => {
  beforeEach(() => {
    getEntropy.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows the distribution", async () => {
    render(<EntropyPanel symbol="BTCUSDT" interval="1h" />);

    expect(getEntropy).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("entropy-normalized")).toHaveTextContent("0.500");
    expect(screen.getByTestId("entropy-distribution")).toHaveTextContent("012 rising");
    expect(screen.getByTestId("entropy-distribution")).toHaveTextContent("60%");
    expect(screen.getByText(/order 3/)).toBeInTheDocument();
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<EntropyPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("entropy-normalized");

    rerender(<EntropyPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() => expect(getEntropy).toHaveBeenLastCalledWith("ETHUSDT", "1d"));
  });

  it("reports a failed read", async () => {
    getEntropy.mockRejectedValue(new Error("boom"));

    render(<EntropyPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("names patterns and entropy bands", () => {
    expect(patternName("012")).toBe("rising");
    expect(patternName("210")).toBe("falling");
    expect(patternName("999")).toBe("999");
    expect(entropyLabel(0.95)).toBe("near-random");
    expect(entropyLabel(0.7)).toBe("mixed");
    expect(entropyLabel(0.3)).toBe("structured");
  });
});
