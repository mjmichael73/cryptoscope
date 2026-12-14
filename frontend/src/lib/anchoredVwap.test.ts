import { describe, expect, it } from 'vitest';
import { anchoredVwapOverlays } from './anchoredVwap';
import type { AnchoredVwapSeries } from '../types';

function series(overrides: Partial<AnchoredVwapSeries> = {}): AnchoredVwapSeries {
  return {
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 2_000,
    anchor_ms: 0,
    bands: 2,
    points: [
      { open_time_ms: 0, vwap: 100, upper: [101, 102], lower: [99, 98], cumulative_volume: 1 },
      { open_time_ms: 60_000, vwap: 105, upper: [107, 109], lower: [103, 101], cumulative_volume: 3 },
    ],
    ...overrides,
  };
}

describe('anchoredVwapOverlays', () => {
  it('draws the mean plus an upper and lower line per band', () => {
    const overlays = anchoredVwapOverlays(series());

    expect(overlays.map((overlay) => overlay.key)).toEqual([
      'avwap',
      'avwap_upper_1',
      'avwap_lower_1',
      'avwap_upper_2',
      'avwap_lower_2',
    ]);
    expect(overlays[0].points).toEqual([
      { time_ms: 0, value: 100 },
      { time_ms: 60_000, value: 105 },
    ]);
    expect(overlays[1].points[1]).toEqual({ time_ms: 60_000, value: 107 });
    expect(overlays[2].points[1]).toEqual({ time_ms: 60_000, value: 103 });
  });

  it('contributes nothing without points', () => {
    expect(anchoredVwapOverlays(null)).toEqual([]);
    expect(anchoredVwapOverlays(series({ points: [] }))).toEqual([]);
  });

  it('honours the requested band count', () => {
    expect(anchoredVwapOverlays(series({ bands: 1 }))).toHaveLength(3);
    expect(anchoredVwapOverlays(series({ bands: 3 }))).toHaveLength(7);
  });
});
