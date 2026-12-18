import { describe, expect, it } from 'vitest';
import type {
  Candle,
  PaChartPattern,
  PaStructureEvent,
  PaSwing,
  PaTrendline,
} from '../types';
import {
  eventLines,
  patternLines,
  priceActionForSeries,
  swingMarks,
  trendlineLines,
} from './priceActionOverlays';
import type { PriceActionReport } from '../types';

function candles(count: number): Candle[] {
  return Array.from({ length: count }, (_, index) => ({
    open_time_ms: index * 60_000,
    open: 100,
    high: 101,
    low: 99,
    close: 100,
    volume: 1,
  }));
}

describe('priceActionOverlays', () => {
  it('draws an event as a horizontal segment between the swing and the break', () => {
    const event: PaStructureEvent = {
      kind: 'bos',
      direction: 'bullish',
      level: 105,
      swing_time_ms: 60_000,
      open_time_ms: 180_000,
      close: 106,
      confluence: [],
    };

    const [line] = eventLines([event], candles(5));

    expect(line.values).toEqual([undefined, 105, 105, 105, undefined]);
    expect(line.dashed).toBe(true);
    expect(line.color).toBe('#22c55e');
    expect(line.label).toBe('BOS 105');
  });

  it('leaves trendline values undefined outside its range', () => {
    const line: PaTrendline = {
      kind: 'support',
      slope_per_bar: 1,
      start_ms: 60_000,
      end_ms: 180_000,
      points: [
        { open_time_ms: 60_000, price: 100 },
        { open_time_ms: 180_000, price: 102 },
      ],
      touches: 2,
      broken: false,
      broken_at_ms: null,
      channel_offset: 5,
      channel_points: [
        { open_time_ms: 60_000, price: 105 },
        { open_time_ms: 180_000, price: 107 },
      ],
    };

    const lines = trendlineLines([line], candles(5));

    expect(lines).toHaveLength(2);
    expect(lines[0].values).toEqual([undefined, 100, 101, 102, undefined]);
    expect(lines[1].values).toEqual([undefined, 105, 106, 107, undefined]);
    expect(lines[1].dashed).toBe(true);
  });

  it('dashes a forming pattern and solidifies a confirmed one', () => {
    const pattern: PaChartPattern = {
      name: 'double_top',
      family: 'reversal',
      direction: 'bearish',
      status: 'forming',
      points: [
        { open_time_ms: 0, price: 100 },
        { open_time_ms: 120_000, price: 95 },
      ],
      trigger: 95,
      invalidation: 100,
      target: 90,
      breakout_ms: null,
      touches: 2,
      confluence: [],
    };

    expect(patternLines([pattern], candles(5))[0].dashed).toBe(true);
    expect(
      patternLines([{ ...pattern, status: 'confirmed' }], candles(5))[0].dashed,
    ).toBe(false);
  });

  it('maps only labeled swings to marks', () => {
    const swings: PaSwing[] = [
      { kind: 'high', price: 100, open_time_ms: 0, confirmed_at_ms: 0, label: 'HH' },
      { kind: 'low', price: 90, open_time_ms: 60_000, confirmed_at_ms: 60_000, label: null },
    ];

    expect(swingMarks(swings)).toEqual([
      { open_time_ms: 0, price: 100, label: 'HH', tone: 'high' },
    ]);
  });

  it('drops a report that belongs to another symbol or interval', () => {
    const report = { symbol: 'ETHUSDT', interval: '1m' } as PriceActionReport;

    expect(priceActionForSeries(report, 'BTCUSDT', '1m')).toBeNull();
    expect(priceActionForSeries(report, 'ETHUSDT', '1h')).toBeNull();
    expect(priceActionForSeries(report, 'ETHUSDT', '1m')).toBe(report);
    expect(priceActionForSeries(null, 'BTCUSDT', '1m')).toBeNull();
  });
});
