/**
 * Equity history for the portfolio sparkline.
 *
 * Pure: candles come in, one point per timestamp goes out. The series marks
 * the *current* holdings across history, carrying each symbol's last close
 * forward so a gap in one series never zeroes the equity.
 */

export interface SeriesHolding {
  symbol: string;
  quantity: number;
  side?: string;
}

export interface CandlePoint {
  open_time_ms: number;
  close: number;
}

export interface EquityPoint {
  time: number;
  equity: number;
  /** Benchmark return since its first price, in percent; null before it. */
  benchmarkPct: number | null;
}

export function buildEquitySeries(
  holdings: SeriesHolding[],
  candlesBySymbol: Record<string, CandlePoint[]>,
  benchmarkSymbol?: string,
): EquityPoint[] {
  const bySymbol = new Map<string, Map<number, number>>();
  const times = new Set<number>();
  for (const [symbol, candles] of Object.entries(candlesBySymbol)) {
    const indexed = new Map<number, number>();
    for (const candle of candles) {
      indexed.set(candle.open_time_ms, candle.close);
      times.add(candle.open_time_ms);
    }
    bySymbol.set(symbol, indexed);
  }

  const held = holdings.filter((holding) => bySymbol.has(holding.symbol));
  const sortedTimes = [...times].sort((a, b) => a - b);
  const lastPrice = new Map<string, number>();
  let benchmarkBase: number | null = null;

  return sortedTimes.map((time) => {
    for (const [symbol, indexed] of bySymbol) {
      const price = indexed.get(time);
      if (price !== undefined) lastPrice.set(symbol, price);
    }

    const equity = held.reduce(
      (total, holding) => total + holding.quantity * (lastPrice.get(holding.symbol) ?? 0),
      0,
    );

    let benchmarkPct: number | null = null;
    if (benchmarkSymbol) {
      const price = lastPrice.get(benchmarkSymbol);
      if (price !== undefined) {
        benchmarkBase ??= price;
        benchmarkPct = (price / benchmarkBase - 1) * 100;
      }
    }

    return { time, equity, benchmarkPct };
  });
}
