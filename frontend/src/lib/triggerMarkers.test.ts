import { describe, expect, it } from 'vitest';
import { alertTriggerMarkerPoints } from './triggerMarkers';
import type { AlertTriggerMarker, Candle } from '../types';

const candles: Candle[] = [
  { open_time_ms: 1000, open: 10, high: 12, low: 9, close: 11, volume: 1 },
  { open_time_ms: 2000, open: 11, high: 13, low: 10, close: 12, volume: 1 },
  { open_time_ms: 3000, open: 12, high: 14, low: 11, close: 13, volume: 1 },
];

const marker = (triggered_at_ms: number, price: number): AlertTriggerMarker => ({
  id: `rule:${triggered_at_ms}`,
  rule_id: 'rule',
  symbol: 'BTCUSDT',
  comparator: 'above',
  threshold: 10,
  current_value: price,
  price,
  triggered_at_ms,
  interval: '1m',
});

describe('alertTriggerMarkerPoints', () => {
  it('aligns triggers to the candle containing their timestamp', () => {
    const points = alertTriggerMarkerPoints(candles, [marker(1500, 11.5), marker(2500, 12.5)]);
    expect([...points.entries()]).toEqual([[1000, 11.5], [2000, 12.5]]);
  });

  it('keeps the last marker on a candle with multiple triggers and ignores outside timestamps', () => {
    const points = alertTriggerMarkerPoints(candles, [
      marker(500, 5),
      marker(1200, 11.2),
      marker(1800, 12.8),
      marker(9000, 99),
    ]);
    expect([...points.entries()]).toEqual([[1000, 12.8]]);
  });
});
