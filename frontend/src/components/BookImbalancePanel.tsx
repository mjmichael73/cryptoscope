import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { BookImbalanceReport } from "../types";

interface Props {
  symbol: string;
}

export function pressureLabel(pressure: BookImbalanceReport["pressure"]): string {
  if (pressure === "buyers") return "Buyers";
  if (pressure === "sellers") return "Sellers";
  return "Balanced";
}

export function pressureTone(pressure: BookImbalanceReport["pressure"]): string {
  if (pressure === "buyers") return "text-green-400";
  if (pressure === "sellers") return "text-red-400";
  return "text-gray-400";
}

const WIDTH = 100;
const HEIGHT = 20;
const CENTER = HEIGHT / 2;

function signed(value: number): string {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
}

/**
 * Resting liquidity pressure from stored depth snapshots. The strip is the
 * imbalance series (green bids, red asks, centered at zero): the mean names
 * the dominant side and the trend says whether the book is loading up or
 * fading, while the spread prices what crossing it costs.
 */
export default function BookImbalancePanel({ symbol }: Props) {
  const [report, setReport] = useState<BookImbalanceReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getBookImbalance(symbol)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error ? cause.message : "failed to read the book",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol]);

  const slot = report && report.points.length > 0 ? WIDTH / report.points.length : WIDTH;

  return (
    <section
      aria-label={`Order-book imbalance for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Order-book imbalance — {symbol}
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.snapshots} snapshots
            {report.skipped > 0 && ` · ${report.skipped} skipped`}
            {report.sources.length > 0 && ` · ${report.sources.join(", ")}`}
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
        <p className="text-xs text-gray-500">No depth snapshots in this window.</p>
      )}

      {report && report.points.length > 0 && (
        <>
          <svg
            data-testid="imbalance-series"
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            className="mb-2 h-12 w-full"
            role="img"
            aria-label="imbalance series"
          >
            <line
              x1="0"
              x2={WIDTH}
              y1={CENTER}
              y2={CENTER}
              strokeWidth="0.3"
              className="stroke-gray-600"
              vectorEffect="non-scaling-stroke"
            />
            {report.points.map((point, index) => {
              const height = point.imbalance * (HEIGHT / 2 - 1);
              return (
                <rect
                  key={point.ts_ms}
                  x={index * slot + slot * 0.15}
                  y={height >= 0 ? CENTER - height : CENTER}
                  width={slot * 0.7}
                  height={Math.abs(height)}
                  className={point.imbalance >= 0 ? "fill-green-500/70" : "fill-red-500/70"}
                />
              );
            })}
          </svg>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Pressure</dt>
              <dd
                data-testid="imbalance-pressure"
                className={pressureTone(report.pressure)}
              >
                {pressureLabel(report.pressure)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Mean</dt>
              <dd className="text-gray-300">
                mean {signed(report.mean_imbalance)} · trend{" "}
                {signed(report.trend)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Spread</dt>
              <dd className="text-gray-300">
                spread {report.mean_spread_bps.toFixed(2)} bps
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Mid drift</dt>
              <dd className="text-gray-300">
                {signed(report.mid_drift_bps)} bps
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
