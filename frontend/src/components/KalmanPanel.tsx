import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { KalmanPoint, KalmanReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

export function trendLabel(trend: KalmanPoint["trend"]): string {
  if (trend === "up") return "Uptrend";
  if (trend === "down") return "Downtrend";
  return "Flat";
}

export function trendTone(trend: KalmanPoint["trend"]): string {
  if (trend === "up") return "text-green-400";
  if (trend === "down") return "text-red-400";
  return "text-gray-400";
}

const WIDTH = 100;
const HEIGHT = 40;
const PAD = 2;

/** Map the filtered series into a viewBox, with the ±2σ band behind it. */
function geometry(points: KalmanPoint[]): { band: string; line: string } | null {
  if (points.length === 0) return null;
  const lowers = points.map((point) => point.level - 2 * point.sigma);
  const uppers = points.map((point) => point.level + 2 * point.sigma);
  const low = Math.min(...lowers);
  const high = Math.max(...uppers);
  const span = high - low || 1;
  const x = (index: number) =>
    points.length === 1 ? WIDTH / 2 : (index / (points.length - 1)) * WIDTH;
  const y = (value: number) =>
    HEIGHT - PAD - ((value - low) / span) * (HEIGHT - 2 * PAD);
  const band = [
    ...uppers.map((value, index) => `${x(index).toFixed(2)},${y(value).toFixed(2)}`),
    ...lowers
      .map((value, index) => `${x(index).toFixed(2)},${y(value).toFixed(2)}`)
      .reverse(),
  ].join(" ");
  const line = points
    .map((point, index) => `${x(index).toFixed(2)},${y(point.level).toFixed(2)}`)
    .join(" ");
  return { band, line };
}

/**
 * The Kalman trend filter. The band is the filter's own uncertainty: it is
 * narrow where the estimate has settled and wide where the data is noisy or
 * the trend is turning, which is the part a moving average hides.
 */
export default function KalmanPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<KalmanReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getKalman(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load the filter");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const shape = report ? geometry(report.points) : null;

  return (
    <section
      aria-label={`Kalman trend filter for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Kalman trend filter — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.bars} bars · observation σ {report.measurement_std.toFixed(3)}
          </span>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
      {loading && !report && (
        <div className="flex h-24 items-center justify-center text-gray-500">
          Loading...
        </div>
      )}

      {report && report.points.length === 0 && (
        <p className="text-xs text-gray-500">No bars in this window.</p>
      )}

      {report && shape && (
        <>
          <svg
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            className="mb-3 h-16 w-full"
            role="img"
            aria-label="filtered level with two-sigma band"
          >
            <polygon
              data-testid="kalman-band"
              points={shape.band}
              className="fill-blue-500/15"
            />
            <polyline
              data-testid="kalman-level"
              points={shape.line}
              fill="none"
              strokeWidth="0.8"
              className="stroke-blue-400"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Trend</dt>
              <dd data-testid="kalman-trend" className={trendTone(report.trend)}>
                {trendLabel(report.trend)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Slope</dt>
              <dd className="text-gray-300">
                {report.final_slope_pct >= 0 ? "+" : ""}
                {report.final_slope_pct.toFixed(2)}% per bar
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Level</dt>
              <dd className="text-gray-300">{report.final_level.toFixed(2)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Bars</dt>
              <dd className="text-gray-300">
                {report.up_bars} up · {report.down_bars} down · {report.flat_bars} flat
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
