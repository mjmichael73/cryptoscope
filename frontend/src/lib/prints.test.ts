import { describe, expect, it } from "vitest";
import { alignPrintsToCandles, largestPrintPerCandle, paperFillMarkers } from "./prints";
import type { Candle, LargePrint, PaperFillMarker } from "../types";

const candles: Candle[] = [
  { open_time_ms: 0, open: 1, high: 1, low: 1, close: 1, volume: 1 },
  { open_time_ms: 60_000, open: 1, high: 1, low: 1, close: 1, volume: 1 },
  { open_time_ms: 120_000, open: 1, high: 1, low: 1, close: 1, volume: 1 },
];

function print(ts_ms: number, price = 100): LargePrint {
  return { ts_ms, price, size: 1, buy: true, notional: price };
}

describe("alignPrintsToCandles", () => {
  it("maps a print to the candle whose window contains it", () => {
    const markers = alignPrintsToCandles(candles, [print(90_000)]);
    expect(markers).toHaveLength(1);
    expect(markers[0].time_ms).toBe(60_000);
  });

  it("keeps a print in the bar that is still forming on the last candle", () => {
    const markers = alignPrintsToCandles(candles, [print(150_000)]);
    expect(markers).toHaveLength(1);
    expect(markers[0].time_ms).toBe(120_000);
  });

  it("drops a print from before the loaded window", () => {
    const markers = alignPrintsToCandles(candles, [print(-1)]);
    expect(markers).toHaveLength(0);
  });

  it("returns nothing without candles", () => {
    expect(alignPrintsToCandles([], [print(1)])).toEqual([]);
  });
});

describe("largestPrintPerCandle", () => {
  it("keeps the largest print per side and candle", () => {
    const markers = alignPrintsToCandles(candles, [
      { ts_ms: 10_000, price: 100, size: 1, buy: true, notional: 100 },
      { ts_ms: 20_000, price: 105, size: 2, buy: true, notional: 210 },
      { ts_ms: 30_000, price: 101, size: 1, buy: false, notional: 101 },
    ]);
    const { buy, sell } = largestPrintPerCandle(markers);
    expect(buy.get(0)?.price).toBe(105);
    expect(sell.get(0)?.price).toBe(101);
    expect(sell.size).toBe(1);
  });
});

function fill(
  fill_time_ms: number,
  side: string,
  price = 100,
): PaperFillMarker {
  return {
    portfolio_id: "paper-1",
    side,
    price,
    size: 1,
    notional: price,
    fill_time_ms,
  };
}

describe("paperFillMarkers", () => {
  it("aligns fills to their candle and keeps the newest per side", () => {
    const { buy, sell } = paperFillMarkers(candles, [
      fill(90_000, "buy", 10),
      fill(100_000, "buy", 11),
      fill(110_000, "sell", 12),
    ]);
    expect(buy.get(60_000)?.price).toBe(11);
    expect(sell.get(60_000)?.price).toBe(12);
    expect(buy.size).toBe(1);
  });

  it("keeps a fill in the forming bar on the last candle", () => {
    const { buy } = paperFillMarkers(candles, [fill(150_000, "buy")]);
    expect(buy.get(120_000)).toBeDefined();
  });

  it("drops a fill before the loaded window", () => {
    const { buy } = paperFillMarkers(candles, [fill(-1, "buy")]);
    expect(buy.size).toBe(0);
  });
});
