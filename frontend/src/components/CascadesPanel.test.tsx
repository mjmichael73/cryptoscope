import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CascadesPanel, { directionLabel, followTone } from "./CascadesPanel";
import type { CascadesReport } from "../types";

const { getCascades } = vi.hoisted(() => ({ getCascades: vi.fn() }));

vi.mock("../api/client", () => ({ client: { getCascades } }));

function report(overrides: Partial<CascadesReport> = {}): CascadesReport {
  return {
    symbol: "BTCUSDT",
    interval: "1h",
    from_ms: 0,
    to_ms: 100,
    bars: 120,
    wick_body_ratio: 2,
    wick_atr: 1.5,
    volume_mult: 2,
    follow_bars: 5,
    long_events: 1,
    short_events: 1,
    events: [
      {
        direction: "long-liquidation",
        start_ms: 60_000,
        end_ms: 60_000,
        bars: 1,
        volume: 42,
        max_wick_pct: 1.2,
        low: 90,
        high: 101,
        follow_through_pct: 2.5,
      },
      {
        direction: "short-liquidation",
        start_ms: 90_000,
        end_ms: 92_000,
        bars: 2,
        volume: 80,
        max_wick_pct: 2.1,
        low: 99,
        high: 110,
        follow_through_pct: -1.5,
      },
    ],
    ...overrides,
  };
}

describe("CascadesPanel", () => {
  beforeEach(() => {
    getCascades.mockReset().mockResolvedValue(report());
  });

  it("reads the current series and lists events newest first", async () => {
    render(<CascadesPanel symbol="BTCUSDT" interval="1h" />);

    expect(getCascades).toHaveBeenCalledWith("BTCUSDT", "1h");
    const rows = await screen.findAllByTestId("cascade-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Short squeeze");
    expect(rows[1]).toHaveTextContent("Long flush");
    expect(screen.getByText("+2.50%")).toBeInTheDocument();
    expect(screen.getByText("-1.50%")).toBeInTheDocument();
  });

  it("shows the empty state when nothing flushed", async () => {
    getCascades.mockResolvedValue(
      report({ events: [], long_events: 0, short_events: 0 }),
    );

    render(<CascadesPanel symbol="BTCUSDT" interval="1h" />);

    expect(
      await screen.findByText("No wick-and-volume flushes in this window."),
    ).toBeInTheDocument();
  });

  it("re-reads when the series changes", async () => {
    const { rerender } = render(<CascadesPanel symbol="BTCUSDT" interval="1h" />);
    await screen.findAllByTestId("cascade-row");

    rerender(<CascadesPanel symbol="ETHUSDT" interval="1d" />);

    await waitFor(() => expect(getCascades).toHaveBeenLastCalledWith("ETHUSDT", "1d"));
  });

  it("reports a failed read", async () => {
    getCascades.mockRejectedValue(new Error("boom"));

    render(<CascadesPanel symbol="BTCUSDT" interval="1h" />);

    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });

  it("labels directions and tones follow-through by sign", () => {
    expect(directionLabel("long-liquidation")).toBe("Long flush");
    expect(directionLabel("short-liquidation")).toBe("Short squeeze");
    expect(followTone(1)).toContain("green");
    expect(followTone(-1)).toContain("red");
    expect(followTone(null)).toContain("gray");
  });
});
