import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { alignPrintsToCandles, largestPrintPerCandle, paperFillMarkers } from "../lib/prints";
import { alertTriggerMarkerPoints } from "../lib/triggerMarkers";
import {
  eventLines,
  patternLines,
  swingMarks,
  trendlineLines,
} from "../lib/priceActionOverlays";
import type {
  AlertTriggerMarker,
  BacktestTrigger,
  Candle,
  CandlePattern,
  ChartNote,
  FibLevel,
  IndicatorPoint,
  LargePrint,
  PaChartPattern,
  PaStructureEvent,
  PaSwing,
  PaTrendline,
  PaperFillMarker,
  PriceLevel,
} from "../types";

/** A price-scale indicator drawn as a line over the candles. */
export interface ChartOverlay {
  key: string;
  label: string;
  color: string;
  points: IndicatorPoint[];
}

/** An imbalance zone drawn as a faint band behind the candles. */
export interface ChartZone {
  kind: "bullish" | "bearish";
  top: number;
  bottom: number;
}

interface Props {
  candles: Candle[];
  /** Trigger points to mark on the candle whose close produced them. */
  markers?: BacktestTrigger[];
  /** Overlay lines, such as moving averages or Bollinger bands. */
  overlays?: ChartOverlay[];
  /** Individual large prints; the chart aligns them to candle windows. */
  prints?: LargePrint[];
  /** Paper fills across the tenant's portfolios, drawn at their fill price. */
  paperFills?: PaperFillMarker[];
  /** Tenant alert triggers drawn at the value that fired the rule. */
  alertTriggers?: AlertTriggerMarker[];
  /** Clustered support and resistance prices drawn as horizontal lines. */
  levels?: PriceLevel[];
  /** Candlestick pattern hits drawn as markers on their bar. */
  patterns?: CandlePattern[];
  /** Trade-journal notes drawn at their anchor price. */
  notes?: ChartNote[];
  /** Unmitigated imbalance zones drawn as bands behind the candles. */
  zones?: ChartZone[];
  /** Fibonacci ladder prices drawn as labelled horizontal lines. */
  fibLevels?: FibLevel[];
  /** Price-action swing pivots labeled HH/HL/LH/LL. */
  paSwings?: PaSwing[];
  /** BOS/CHoCH segments from the broken swing to the break candle. */
  paEvents?: PaStructureEvent[];
  /** Fitted support/resistance lines and their channels. */
  paTrendlines?: PaTrendline[];
  /** Classical chart-pattern outlines. */
  paPatterns?: PaChartPattern[];
}

interface SwingLabelProps {
  cx?: number;
  cy?: number;
  payload?: { pa_swing_label?: string; pa_swing_tone?: "high" | "low" };
}

/** Text label for one swing pivot, above a high and below a low. */
function SwingLabel({ cx, cy, payload }: SwingLabelProps) {
  if (cx === undefined || cy === undefined || !payload?.pa_swing_label) {
    return null;
  }
  const above = payload.pa_swing_tone === "high";
  return (
    <text
      x={cx}
      y={above ? cy - 6 : cy + 12}
      textAnchor="middle"
      fontSize={9}
      fill={above ? "#f87171" : "#4ade80"}
    >
      {payload.pa_swing_label}
    </text>
  );
}

function formatTime(ms: number): string {
  const d = new Date(ms);
  return `${d.getHours().toString().padStart(2, "0")}:${d.getMinutes().toString().padStart(2, "0")}`;
}

export default function CandleChart({
  candles,
  markers = [],
  overlays = [],
  prints = [],
  paperFills = [],
  alertTriggers = [],
  levels = [],
  patterns = [],
  notes = [],
  zones = [],
  fibLevels = [],
  paSwings = [],
  paEvents = [],
  paTrendlines = [],
  paPatterns = [],
}: Props) {
  // Recharts draws one point per row and series, so a bar with several prints
  // shows its largest buy and largest sell; the count is stated in the page.
  const printPoints = largestPrintPerCandle(alignPrintsToCandles(candles, prints));
  // Paper fills use the same candle bucketing; one marker per side per bar.
  const fillPoints = paperFillMarkers(candles, paperFills);
  const alertPoints = alertTriggerMarkerPoints(candles, alertTriggers);
  // Markers are keyed by candle open time, so a trigger is only drawn when its
  // candle is part of the requested range.
  const markerCloseByOpen = new Map(
    markers.map((marker) => [marker.open_time_ms, marker.close]),
  );
  // Overlay series can start later than the candles (a moving average needs a
  // full window), so each value is looked up by the candle's open time.
  const overlayValues = overlays.map((overlay) => ({
    ...overlay,
    values: new Map(overlay.points.map((point) => [point.time_ms, point.value])),
  }));
  // A bar can match several patterns; the chart keeps one marker per
  // direction so overlapping hits do not stack on the same point.
  const patternByOpen = new Map<
    number,
    { bullish?: number; bearish?: number; neutral?: number }
  >();
  for (const hit of patterns) {
    const row = patternByOpen.get(hit.open_time_ms) ?? {};
    if (row[hit.direction] === undefined) row[hit.direction] = hit.price;
    patternByOpen.set(hit.open_time_ms, row);
  }
  // Notes are anchored to a candle time; when several share one, the newest
  // drawn marker is the first in the list, which the panel returns oldest first.
  const notePriceByOpen = new Map(
    notes.map((note) => [note.open_time_ms, note.price]),
  );
  // Price-action segments are interpolated onto candle rows so the line only
  // exists between its anchors; the x axis is HH:MM and repeats across days,
  // so category-axis reference segments would attach to the wrong bar.
  const paLines = [
    ...eventLines(paEvents, candles),
    ...trendlineLines(paTrendlines, candles),
    ...patternLines(paPatterns, candles),
  ];
  const swingByOpen = new Map(
    swingMarks(paSwings).map((mark) => [mark.open_time_ms, mark]),
  );
  const data = candles.map((c, index) => {
    const swing = swingByOpen.get(c.open_time_ms);
    const row: Record<string, string | number | undefined> = {
      ...c,
      t: formatTime(c.open_time_ms),
      color: c.close >= c.open ? "#22c55e" : "#ef4444",
      trigger_close: markerCloseByOpen.get(c.open_time_ms),
      large_buy: printPoints.buy.get(c.open_time_ms)?.price,
      large_sell: printPoints.sell.get(c.open_time_ms)?.price,
      paper_buy: fillPoints.buy.get(c.open_time_ms)?.price,
      paper_sell: fillPoints.sell.get(c.open_time_ms)?.price,
      alert_trigger_price: alertPoints.get(c.open_time_ms),
      pattern_bullish: patternByOpen.get(c.open_time_ms)?.bullish,
      pattern_bearish: patternByOpen.get(c.open_time_ms)?.bearish,
      pattern_neutral: patternByOpen.get(c.open_time_ms)?.neutral,
      note_price: notePriceByOpen.get(c.open_time_ms),
      pa_swing_price: swing?.price,
      pa_swing_label: swing?.label,
      pa_swing_tone: swing?.tone,
    };
    for (const overlay of overlayValues) {
      row[overlay.key] = overlay.values.get(c.open_time_ms);
    }
    for (const line of paLines) {
      row[line.key] = line.values[index];
    }
    return row;
  });

  if (data.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center text-gray-500">
        No candle data
      </div>
    );
  }

  return (
    <ResponsiveContainer width="100%" height={350}>
      <ComposedChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
        <XAxis dataKey="t" stroke="#94a3b8" tick={{ fontSize: 11 }} />
        <YAxis
          domain={["auto", "auto"]}
          stroke="#94a3b8"
          tick={{ fontSize: 11 }}
          tickFormatter={(v: number) => v.toFixed(2)}
        />
        <Tooltip
          contentStyle={{
            background: "#1e293b",
            border: "1px solid #334155",
            borderRadius: 6,
            fontSize: 12,
          }}
          labelStyle={{ color: "#94a3b8" }}
          formatter={(v: number) => v.toFixed(2)}
        />
        <Bar dataKey="volume" fill="#334155" opacity={0.3} barSize={6} />
        <Line
          type="monotone"
          dataKey="close"
          stroke="#a78bfa"
          strokeWidth={2}
          dot={false}
        />
        {overlayValues.map((overlay) => (
          <Line
            key={overlay.key}
            type="monotone"
            dataKey={overlay.key}
            name={overlay.label}
            stroke={overlay.color}
            strokeWidth={1.5}
            dot={false}
            connectNulls
            isAnimationActive={false}
          />
        ))}
        {paLines.map((line) => (
          <Line
            key={line.key}
            type="linear"
            dataKey={line.key}
            name={line.label}
            stroke={line.color}
            strokeWidth={1.5}
            strokeDasharray={line.dashed ? "4 4" : undefined}
            dot={false}
            connectNulls={false}
            isAnimationActive={false}
          />
        ))}
        {paSwings.length > 0 && (
          <Scatter
            dataKey="pa_swing_price"
            name="Swing"
            fill="#94a3b8"
            shape={<SwingLabel />}
            isAnimationActive={false}
          />
        )}
        {zones.map((zone, index) => (
          <ReferenceArea
            key={`zone-${zone.kind}-${zone.top}-${zone.bottom}-${index}`}
            y1={zone.bottom}
            y2={zone.top}
            fill={zone.kind === "bullish" ? "#22c55e" : "#ef4444"}
            fillOpacity={0.1}
            stroke={zone.kind === "bullish" ? "#22c55e" : "#ef4444"}
            strokeOpacity={0.35}
            ifOverflow="hidden"
          />
        ))}
        {fibLevels.map((level) => (
          <ReferenceLine
            key={`fib-${level.kind}-${level.ratio}`}
            y={level.price}
            stroke={level.kind === "extension" ? "#f59e0b" : "#eab308"}
            strokeDasharray="2 4"
            strokeOpacity={0.4}
            ifOverflow="hidden"
            label={{
              value: `fib ${level.label}`,
              position: "insideBottomLeft",
              fill: "#ca8a04",
              fontSize: 9,
            }}
          />
        ))}
        {levels.map((level) => {
          const color = level.kind === "support" ? "#22c55e" : "#ef4444";
          return (
            <ReferenceLine
              key={`${level.kind}-${level.price}`}
              y={level.price}
              stroke={color}
              strokeDasharray="4 3"
              strokeOpacity={0.6}
              ifOverflow="hidden"
              label={{
                value: `${level.kind === "support" ? "S" : "R"} ${level.price.toFixed(2)}`,
                position: "insideTopRight",
                fill: color,
                fontSize: 10,
              }}
            />
          );
        })}
        {markers.length > 0 && (
          <Scatter
            dataKey="trigger_close"
            name="Trigger"
            fill="#fbbf24"
            stroke="#0f172a"
            strokeWidth={1}
            isAnimationActive={false}
          />
        )}
        {printPoints.buy.size > 0 && (
          <Scatter
            dataKey="large_buy"
            name="Large taker buy"
            fill="#22c55e"
            shape="triangle"
            isAnimationActive={false}
          />
        )}
        {printPoints.sell.size > 0 && (
          <Scatter
            dataKey="large_sell"
            name="Large taker sell"
            fill="#ef4444"
            shape="triangle"
            isAnimationActive={false}
          />
        )}
        {fillPoints.buy.size > 0 && (
          <Scatter
            dataKey="paper_buy"
            name="Paper buy"
            fill="#34d399"
            shape="star"
            isAnimationActive={false}
          />
        )}
        {fillPoints.sell.size > 0 && (
          <Scatter
            dataKey="paper_sell"
            name="Paper sell"
            fill="#f87171"
            shape="star"
            isAnimationActive={false}
          />
        )}
        {alertPoints.size > 0 && (
          <Scatter
            dataKey="alert_trigger_price"
            name="Alert trigger"
            fill="#f472b6"
            stroke="#0f172a"
            strokeWidth={1}
            shape="diamond"
            isAnimationActive={false}
          />
        )}
        {patterns.some((hit) => hit.direction === "bullish") && (
          <Scatter
            dataKey="pattern_bullish"
            name="Bullish pattern"
            fill="#22c55e"
            shape="triangle"
            isAnimationActive={false}
          />
        )}
        {patterns.some((hit) => hit.direction === "bearish") && (
          <Scatter
            dataKey="pattern_bearish"
            name="Bearish pattern"
            fill="#ef4444"
            shape="diamond"
            isAnimationActive={false}
          />
        )}
        {patterns.some((hit) => hit.direction === "neutral") && (
          <Scatter
            dataKey="pattern_neutral"
            name="Neutral pattern"
            fill="#fbbf24"
            shape="cross"
            isAnimationActive={false}
          />
        )}
        {notes.length > 0 && (
          <Scatter
            dataKey="note_price"
            name="Chart note"
            fill="#f59e0b"
            stroke="#0f172a"
            strokeWidth={1}
            shape="star"
            isAnimationActive={false}
          />
        )}
      </ComposedChart>
    </ResponsiveContainer>
  );
}
