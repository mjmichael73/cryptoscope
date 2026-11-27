import { describe, expect, it } from 'vitest';
import { MIN_BASELINE_POINTS, percentile, spreadBps, spreadStats } from './spread';
import type { Candle } from '../types';

function candle(open_time_ms: number, close: number): Candle {
  return { open_time_ms, open: close, high: close, low: close, close, volume: 1 };
}

describe('spreadBps', () => {
  it('reports the spread relative to the quote leg', () => {
    expect(spreadBps(101, 100)).toBeCloseTo(100);
    expect(spreadBps(99, 100)).toBeCloseTo(-100);
  });
});

describe('percentile', () => {
  it('interpolates between neighbouring values', () => {
    expect(percentile([1, 2, 3, 4, 5], 50)).toBe(3);
    expect(percentile([1, 2, 3, 4, 5], 10)).toBeCloseTo(1.4);
    expect(percentile([1, 2, 3, 4, 5], 90)).toBeCloseTo(4.6);
  });
});

describe('spreadStats', () => {
  it('compares only timestamps both legs have', () => {
    const base = [candle(1_000, 101), candle(2_000, 102)];
    const quote = [candle(1_000, 100)];

    const stats = spreadStats(base, quote);

    expect(stats.points).toEqual([{ time_ms: 1_000, bps: 100 }]);
    expect(stats.aligned).toBe(1);
    expect(stats.missing).toBe(1);
    expect(stats.current).toBe(100);
  });

  it('sorts the series by open time', () => {
    const base = [candle(2_000, 101), candle(1_000, 100)];
    const quote = [candle(1_000, 100), candle(2_000, 100)];

    const stats = spreadStats(base, quote);

    expect(stats.points.map((p) => p.time_ms)).toEqual([1_000, 2_000]);
  });

  it('skips a non-positive quote close instead of dividing by zero', () => {
    const stats = spreadStats([candle(1_000, 101)], [candle(1_000, 0)]);

    expect(stats.points).toEqual([]);
    expect(stats.aligned).toBe(0);
  });

  it('reports the band only once the baseline is large enough', () => {
    const base = Array.from({ length: MIN_BASELINE_POINTS - 1 }, (_, i) =>
      candle(i * 1_000, 101),
    );
    const quote = base.map((c) => candle(c.open_time_ms, 100));

    const stats = spreadStats(base, quote);

    expect(stats.p10).toBeNull();
    expect(stats.p90).toBeNull();
    expect(stats.percentileRank).toBe(100);
  });

  it('summarizes the loaded window with p10/p90 and the current rank', () => {
    // 100, 200, 300, 400 and 500 bps against a flat quote leg.
    const base = [101, 102, 103, 104, 105].map((c, i) => candle(i * 1_000, c));
    const quote = Array.from({ length: 5 }, (_, i) => candle(i * 1_000, 100));

    const stats = spreadStats(base, quote);

    expect(stats.aligned).toBe(5);
    expect(stats.current).toBeCloseTo(500);
    expect(stats.p10).toBeCloseTo(140);
    expect(stats.median).toBeCloseTo(300);
    expect(stats.p90).toBeCloseTo(460);
    expect(stats.percentileRank).toBe(100);
  });
});
