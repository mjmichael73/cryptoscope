import type { ChartOverlay } from "../components/CandleChart";
import type { AnchoredVwapSeries } from "../types";

/** Colours cycle when more than three bands are requested. */
const BAND_COLORS = ["#f59e0b", "#fb7185", "#a855f7"];

/**
 * Turn an anchored VWAP series into chart overlays: the mean plus one upper
 * and one lower line per band. An empty series contributes nothing, so the
 * chart keeps its plain candles until the first read succeeds.
 */
export function anchoredVwapOverlays(
  series: AnchoredVwapSeries | null,
): ChartOverlay[] {
  if (!series || series.points.length === 0) return [];

  const overlays: ChartOverlay[] = [
    {
      key: "avwap",
      label: "Anchored VWAP",
      color: "#f97316",
      points: series.points.map((point) => ({
        time_ms: point.open_time_ms,
        value: point.vwap,
      })),
    },
  ];

  for (let band = 0; band < series.bands; band += 1) {
    const color = BAND_COLORS[band % BAND_COLORS.length];
    overlays.push(
      {
        key: `avwap_upper_${band + 1}`,
        label: `AVWAP +${band + 1}σ`,
        color,
        points: series.points.map((point) => ({
          time_ms: point.open_time_ms,
          value: point.upper[band],
        })),
      },
      {
        key: `avwap_lower_${band + 1}`,
        label: `AVWAP -${band + 1}σ`,
        color,
        points: series.points.map((point) => ({
          time_ms: point.open_time_ms,
          value: point.lower[band],
        })),
      },
    );
  }

  return overlays;
}
