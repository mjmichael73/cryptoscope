import type { Candle, SpreadPoint } from "../types";

/** Percentiles need a baseline; below this the band is not drawn. */
export const MIN_BASELINE_POINTS = 5;

export interface SpreadStats {
  /** Aligned points, oldest first. */
  points: SpreadPoint[];
  aligned: number;
  /** Candles dropped because only one leg has that open time. */
  missing: number;
  p10: number | null;
  median: number | null;
  p90: number | null;
  current: number | null;
  /** Share of the loaded window at or below the newest spread, 0–100. */
  percentileRank: number | null;
}

/** Spread of two venue closes in basis points, relative to the quote leg. */
export function spreadBps(base: number, quote: number): number {
  return ((base - quote) / quote) * 10_000;
}

/** Linear-interpolated percentile of an ascending-sorted series. */
export function percentile(sorted: number[], p: number): number {
  if (sorted.length === 1) return sorted[0];
  const index = (p / 100) * (sorted.length - 1);
  const lower = Math.floor(index);
  const upper = Math.ceil(index);
  return sorted[lower] + (sorted[upper] - sorted[lower]) * (index - lower);
}

/**
 * Pair two candle series by open time and summarize their basis-point spread.
 *
 * Only timestamps both legs have are compared, so a venue that is missing a
 * candle never contributes a spread. The percentile band summarizes the whole
 * loaded window, which the page states next to the chart.
 */
export function spreadStats(
  baseCandles: Candle[],
  quoteCandles: Candle[],
): SpreadStats {
  const quoteCloses = new Map(quoteCandles.map((c) => [c.open_time_ms, c.close]));
  const points: SpreadPoint[] = [];
  for (const candle of baseCandles) {
    const quote = quoteCloses.get(candle.open_time_ms);
    if (quote === undefined || !Number.isFinite(quote) || quote <= 0) continue;
    if (!Number.isFinite(candle.close)) continue;
    points.push({ time_ms: candle.open_time_ms, bps: spreadBps(candle.close, quote) });
  }
  points.sort((a, b) => a.time_ms - b.time_ms);

  const values = points.map((p) => p.bps).sort((a, b) => a - b);
  const hasBaseline = values.length >= MIN_BASELINE_POINTS;
  const current = points.length > 0 ? points[points.length - 1].bps : null;
  const percentileRank =
    current === null || values.length === 0
      ? null
      : (values.filter((v) => v <= current).length / values.length) * 100;

  return {
    points,
    aligned: points.length,
    missing: baseCandles.length + quoteCandles.length - 2 * points.length,
    p10: hasBaseline ? percentile(values, 10) : null,
    median: hasBaseline ? percentile(values, 50) : null,
    p90: hasBaseline ? percentile(values, 90) : null,
    current,
    percentileRank,
  };
}
