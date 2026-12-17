import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import MarkovRegimePanel, {
  durationText,
  probabilityText,
  regimeTone,
} from "./MarkovRegimePanel";
import type { MarkovRegimeReport, RegimeRow } from "../types";

const { getMarkovRegime } = vi.hoisted(() => ({ getMarkovRegime: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getMarkovRegime } }));

function row(overrides: Partial<RegimeRow> = {}): RegimeRow {
  return {
    state: "up",
    observations: 30,
    transitions: 30,
    persistence: 0.9,
    expected_duration: 10,
    stationary: 0.5,
    next_down: 0,
    next_flat: 0.1,
    next_up: 0.9,
    ...overrides,
  };
}

function report(overrides: Partial<MarkovRegimeReport> = {}): MarkovRegimeReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 1_000_000,
    bars: 61,
    returns: 60,
    threshold_bps: 50,
    switching_rate: 0.1,
    current_state: "up",
    next_state: "up",
    next_state_probability: 0.9,
    counts: [
      [0, 0, 0],
      [0, 0, 0],
      [0, 3, 27],
    ],
    states: [
      row({ state: "down", observations: 0, transitions: 0, persistence: 1, expected_duration: null, stationary: 0, next_down: 1, next_flat: 0, next_up: 0 }),
      row({ state: "flat", observations: 0, transitions: 0, persistence: 1, expected_duration: null, stationary: 0, next_down: 0, next_flat: 1, next_up: 0 }),
      row(),
    ],
    ...overrides,
  };
}

describe("MarkovRegimePanel", () => {
  beforeEach(() => {
    getMarkovRegime.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and shows the chain", async () => {
    render(<MarkovRegimePanel symbol="BTCUSDT" interval="1h" />);

    expect(getMarkovRegime).toHaveBeenCalledWith("BTCUSDT", "1h");
    expect(await screen.findByTestId("regime-switching")).toHaveTextContent("10%");
    expect(screen.getByTestId("regime-next")).toHaveTextContent("up (90%)");
    expect(screen.getByTestId("regime-matrix")).toHaveTextContent("90%");
  });

  it("shows a dash for unobserved states", async () => {
    render(<MarkovRegimePanel symbol="BTCUSDT" interval="1h" />);

    await screen.findByTestId("regime-matrix");
    const dashes = screen.getAllByText("–");
    expect(dashes.length).toBeGreaterThan(0);
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<MarkovRegimePanel symbol="BTCUSDT" interval="1h" />);
    await screen.findByTestId("regime-switching");

    rerender(<MarkovRegimePanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() =>
      expect(getMarkovRegime).toHaveBeenLastCalledWith("ETHUSDT", "1d"),
    );
  });

  it("reports a failed read", async () => {
    getMarkovRegime.mockRejectedValue(new Error("boom"));

    render(<MarkovRegimePanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("formats tones, probabilities, and durations", () => {
    expect(regimeTone("up")).toContain("emerald");
    expect(regimeTone("down")).toContain("red");
    expect(regimeTone("flat")).toContain("gray");
    expect(probabilityText(row(), 0.25)).toBe("25%");
    expect(probabilityText(row({ transitions: 0 }), 1)).toBe("–");
    expect(durationText(row())).toBe("10.0 bars");
    expect(durationText(row({ expected_duration: null }))).toBe("–");
  });
});
