import type { Candle, LargePrint, PaperFillMarker, PrintMarker } from "../types";

/** The candle open time that contains a print, or null when it is out of range. */
function bucketOpen(opens: number[], tsMs: number): number | null {
  let low = 0;
  let high = opens.length - 1;
  let found: number | null = null;
  while (low <= high) {
    const mid = Math.floor((low + high) / 2);
    if (opens[mid] <= tsMs) {
      found = opens[mid];
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  return found;
}

/**
 * Aligns individual prints to the candle whose window contains them.
 *
 * The chart draws markers on its candle category axis, so a print has to name a
 * candle rather than a free timestamp. A print after the last bar (including the
 * bar that is still open) is kept on the last bar; a print before the loaded
 * window is dropped rather than attached to the wrong candle.
 */
export function alignPrintsToCandles(
  candles: Candle[],
  prints: LargePrint[],
): PrintMarker[] {
  if (candles.length === 0) return [];
  const opens = candles.map((candle) => candle.open_time_ms);
  const lastOpen = opens[opens.length - 1];

  const markers: PrintMarker[] = [];
  for (const print of prints) {
    let open = bucketOpen(opens, print.ts_ms);
    if (open === null && print.ts_ms > lastOpen) {
      // A print in the bar that is still forming belongs to that bar.
      open = lastOpen;
    }
    if (open === null) continue;
    markers.push({
      time_ms: open,
      price: print.price,
      buy: print.buy,
      notional: print.notional,
    });
  }
  // Keep the notional available to callers that summarize the markers, and
  // sort so tests and tooltips see a stable order.
  return markers.sort(
    (a, b) => a.time_ms - b.time_ms || a.price - b.price,
  );
}

/**
 * Collapses markers onto the candle row for the chart: the largest buy and the
 * largest sell print per candle. Recharts can draw one scatter point per row
 * per series, so a bar with several prints shows its biggest one on each side.
 */
export function largestPrintPerCandle(prints: PrintMarker[]): {
  buy: Map<number, PrintMarker>;
  sell: Map<number, PrintMarker>;
} {
  const buy = new Map<number, PrintMarker>();
  const sell = new Map<number, PrintMarker>();
  for (const print of prints) {
    const target = print.buy ? buy : sell;
    const existing = target.get(print.time_ms);
    if (!existing || print.notional > existing.notional) {
      target.set(print.time_ms, print);
    }
  }
  return { buy, sell };
}

/**
 * Aligns paper fills to their candle and keeps the newest fill per side.
 *
 * Same bucketing as print markers: a fill in the forming bar stays on the last
 * bar, and one before the loaded window is dropped rather than attached to the
 * wrong candle. Recharts draws one point per row and series, so several fills
 * on one bar collapse to the newest buy and the newest sell.
 */
export function paperFillMarkers(
  candles: Candle[],
  fills: PaperFillMarker[],
): { buy: Map<number, PaperFillMarker>; sell: Map<number, PaperFillMarker> } {
  const buy = new Map<number, PaperFillMarker>();
  const sell = new Map<number, PaperFillMarker>();
  if (candles.length === 0) return { buy, sell };
  const opens = candles.map((candle) => candle.open_time_ms);
  const lastOpen = opens[opens.length - 1];
  for (const fill of fills) {
    let open = bucketOpen(opens, fill.fill_time_ms);
    if (open === null && fill.fill_time_ms > lastOpen) open = lastOpen;
    if (open === null) continue;
    const target = fill.side === "sell" ? sell : buy;
    const existing = target.get(open);
    if (!existing || fill.fill_time_ms >= existing.fill_time_ms) {
      target.set(open, fill);
    }
  }
  return { buy, sell };
}
