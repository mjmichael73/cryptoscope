import type {
  Candle,
  PaChartPattern,
  PaStructureEvent,
  PaSwing,
  PaTrendline,
  PriceActionReport,
} from '../types';

/**
 * One line series to merge into the candle chart's data rows.
 *
 * Values are indexed like the candles: a segment owns only the rows between
 * its anchors and leaves the rest undefined, so Recharts never joins two
 * unrelated segments into one line.
 */
export interface OverlayLine {
  key: string;
  label: string;
  color: string;
  dashed: boolean;
  values: (number | undefined)[];
}

/** A swing label drawn above a high or below a low. */
export interface SwingMark {
  open_time_ms: number;
  price: number;
  label: string;
  tone: 'high' | 'low';
}

const BULLISH = '#22c55e';
const BEARISH = '#ef4444';
const NEUTRAL = '#94a3b8';
const SUPPORT = '#f59e0b';
const RESISTANCE = '#a78bfa';

const DIRECTION_COLOR: Record<string, string> = {
  bullish: BULLISH,
  bearish: BEARISH,
  neutral: NEUTRAL,
};

/**
 * The report only when it belongs to the series on screen.
 *
 * A fetch for a new symbol or interval leaves the previous report in state
 * until it resolves (or forever on error), and overlay segments are keyed by
 * timestamp - which repeats across symbols on the same bar grid. Drawing a
 * stale report would put another series' patterns on these candles.
 */
export function priceActionForSeries(
  report: PriceActionReport | null,
  symbol: string,
  interval: string,
): PriceActionReport | null {
  if (!report || report.symbol !== symbol || report.interval !== interval) {
    return null;
  }
  return report;
}

/** Interpolate a price segment onto the candle rows it spans. */
function segmentValues(
  candles: Candle[],
  startMs: number,
  startPrice: number,
  endMs: number,
  endPrice: number,
): (number | undefined)[] {
  const start = candles.findIndex((candle) => candle.open_time_ms === startMs);
  const end = candles.findIndex((candle) => candle.open_time_ms === endMs);
  if (start < 0 || end < 0 || end <= start) {
    return candles.map(() => undefined);
  }
  return candles.map((_, index) => {
    if (index < start || index > end) return undefined;
    const t = (index - start) / (end - start);
    return startPrice + (endPrice - startPrice) * t;
  });
}

/** Swing labels only; unlabeled pivots have nothing to draw. */
export function swingMarks(swings: PaSwing[]): SwingMark[] {
  return swings
    .filter((swing): swing is PaSwing & { label: string } => swing.label !== null)
    .map((swing) => ({
      open_time_ms: swing.open_time_ms,
      price: swing.price,
      label: swing.label,
      tone: swing.kind,
    }));
}

/** BOS/CHoCH as horizontal segments from the broken swing to the break. */
export function eventLines(
  events: PaStructureEvent[],
  candles: Candle[],
): OverlayLine[] {
  return events.map((event, index) => ({
    key: `pa_event_${index}`,
    label: `${event.kind.toUpperCase()} ${event.level}`,
    color: DIRECTION_COLOR[event.direction],
    dashed: true,
    values: segmentValues(
      candles,
      event.swing_time_ms,
      event.level,
      event.open_time_ms,
      event.level,
    ),
  }));
}

/** Trendline and its parallel channel, each only across its own span. */
export function trendlineLines(
  trendlines: PaTrendline[],
  candles: Candle[],
): OverlayLine[] {
  const lines: OverlayLine[] = [];
  trendlines.forEach((trendline, index) => {
    const color = trendline.kind === 'support' ? SUPPORT : RESISTANCE;
    const [first, last] = trendline.points;
    if (!first || !last) return;
    lines.push({
      key: `pa_trend_${index}`,
      label: `${trendline.kind} (${trendline.touches} touches)`,
      color,
      dashed: trendline.broken,
      values: segmentValues(
        candles,
        first.open_time_ms,
        first.price,
        last.open_time_ms,
        last.price,
      ),
    });
    const [channelFirst, channelLast] = trendline.channel_points;
    if (!channelFirst || !channelLast) return;
    lines.push({
      key: `pa_channel_${index}`,
      label: `${trendline.kind} channel`,
      color,
      dashed: true,
      values: segmentValues(
        candles,
        channelFirst.open_time_ms,
        channelFirst.price,
        channelLast.open_time_ms,
        channelLast.price,
      ),
    });
  });
  return lines;
}

/** Pattern outlines as one line per boundary segment. */
export function patternLines(
  patterns: PaChartPattern[],
  candles: Candle[],
): OverlayLine[] {
  const lines: OverlayLine[] = [];
  patterns.forEach((pattern, patternIndex) => {
    const color = DIRECTION_COLOR[pattern.direction];
    for (let index = 1; index < pattern.points.length; index += 1) {
      const previous = pattern.points[index - 1];
      const point = pattern.points[index];
      lines.push({
        key: `pa_pattern_${patternIndex}_${index}`,
        label: pattern.name.replaceAll('_', ' '),
        color,
        dashed: pattern.status !== 'confirmed',
        values: segmentValues(
          candles,
          previous.open_time_ms,
          previous.price,
          point.open_time_ms,
          point.price,
        ),
      });
    }
  });
  return lines;
}
