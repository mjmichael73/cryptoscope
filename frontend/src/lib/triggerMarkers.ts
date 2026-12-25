import type { AlertTriggerMarker, Candle } from '../types';

/** Map each candle's open time to its last alert-trigger marker price. */
export function alertTriggerMarkerPoints(
  candles: Candle[],
  markers: AlertTriggerMarker[],
): Map<number, number> {
  const points = new Map<number, number>();
  if (candles.length === 0 || markers.length === 0) return points;
  const step = candles.length > 1
    ? candles[candles.length - 1].open_time_ms - candles[candles.length - 2].open_time_ms
    : 0;
  const endMs = step > 0
    ? candles[candles.length - 1].open_time_ms + step
    : Number.POSITIVE_INFINITY;
  for (const marker of markers) {
    if (marker.triggered_at_ms >= endMs) continue;
    let index = 0;
    while (
      index + 1 < candles.length &&
      candles[index + 1].open_time_ms <= marker.triggered_at_ms
    ) {
      index += 1;
    }
    const candle = candles[index];
    if (marker.triggered_at_ms >= candle.open_time_ms) {
      points.set(candle.open_time_ms, marker.price);
    }
  }
  return points;
}
