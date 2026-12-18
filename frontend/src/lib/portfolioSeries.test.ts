import { describe, expect, it } from 'vitest';
import { buildEquitySeries } from './portfolioSeries';

const candles = (prices: number[], start = 0, step = 60_000) =>
  prices.map((close, index) => ({ open_time_ms: start + index * step, close }));

describe('buildEquitySeries', () => {
  it('returns nothing without candle history', () => {
    expect(buildEquitySeries([{ symbol: 'BTCUSDT', quantity: 1 }], {})).toEqual([]);
  });

  it('values holdings at each candle', () => {
    const series = buildEquitySeries(
      [{ symbol: 'BTCUSDT', quantity: 2 }],
      { BTCUSDT: candles([100, 120]) },
    );

    expect(series.map((point) => point.equity)).toEqual([200, 240]);
  });

  it('carries the last price forward when a symbol has gaps', () => {
    const series = buildEquitySeries(
      [
        { symbol: 'BTCUSDT', quantity: 1 },
        { symbol: 'ETHUSDT', quantity: 2 },
      ],
      {
        BTCUSDT: [
          { open_time_ms: 0, close: 100 },
          { open_time_ms: 2, close: 300 },
        ],
        ETHUSDT: [{ open_time_ms: 1, close: 10 }],
      },
    );

    // t0: BTC only; t1: BTC 100 carried + ETH 10*2; t2: BTC 300 + ETH carried.
    expect(series.map((point) => [point.time, point.equity])).toEqual([
      [0, 100],
      [1, 120],
      [2, 320],
    ]);
  });

  it('skips holdings with no series at all', () => {
    const series = buildEquitySeries(
      [
        { symbol: 'BTCUSDT', quantity: 1 },
        { symbol: 'UNKNOWN', quantity: 5 },
      ],
      { BTCUSDT: candles([100]) },
    );

    expect(series[0].equity).toBe(100);
  });

  it('normalizes the benchmark to its first price', () => {
    const series = buildEquitySeries(
      [{ symbol: 'ETHUSDT', quantity: 1 }],
      {
        ETHUSDT: candles([50, 55]),
        BTCUSDT: candles([200, 210]),
      },
      'BTCUSDT',
    );

    expect(series.map((point) => point.benchmarkPct)).toEqual([0, expect.closeTo(5, 6)]);
  });

  it('reports no benchmark before its first price', () => {
    const series = buildEquitySeries(
      [{ symbol: 'ETHUSDT', quantity: 1 }],
      {
        ETHUSDT: candles([50, 55], 0),
        BTCUSDT: candles([200, 210], 60_000),
      },
      'BTCUSDT',
    );

    expect(series[0].benchmarkPct).toBeNull();
    expect(series[1].benchmarkPct).toBe(0);
  });
});
