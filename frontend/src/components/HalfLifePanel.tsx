import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { HalfLifeReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

/** What the AR(1) coefficient means for the window. */
export function labelText(label: string): string {
  if (label === "mean_reverting") return "pulls to the mean";
  if (label === "trending") return "trends away";
  return "no reliable pull";
}

function tone(label: string): string {
  if (label === "mean_reverting") return "text-emerald-400";
  if (label === "trending") return "text-amber-400";
  return "text-gray-400";
}

const WIDTH = 100;
const HEIGHT = 32;
const PAD = 1;

/**
 * Ornstein-Uhlenbeck fit. The series is each close's z-score against the
 * fitted process: values beyond ±2 are stretched, and the half-life says how
 * many bars that stretch takes to halve.
 */
export default function HalfLifePanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<HalfLifeReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getHalfLife(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to fit reversion");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  let path = "";
  let limit = 3;
  if (report && report.points.length > 0) {
    limit = Math.max(3, ...report.points.map((point) => Math.ceil(Math.abs(point.z_score))));
    const half = HEIGHT / 2 - PAD;
    const span = report.points.length > 1 ? report.points.length - 1 : 1;
    path = report.points
      .map((point, index) => {
        const x = (index / span) * WIDTH;
        const y = HEIGHT / 2 - (point.z_score / limit) * half;
        return `${x.toFixed(2)},${y.toFixed(2)}`;
      })
      .join(" ");
  }
  const half = HEIGHT / 2 - PAD;
  const y = (z: number) => HEIGHT / 2 - (z / limit) * half;

  return (
    <section
      aria-label={`Mean-reversion half-life for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Mean-reversion half-life — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            φ {report.phi.toFixed(3)} · {report.prices} prices
            {report.skipped > 0 && ` · ${report.skipped} skipped`}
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

      {report && (
        <>
          <svg
            data-testid="half-life-series"
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            className="mb-2 h-12 w-full"
            role="img"
            aria-label="z-score series"
          >
            <line x1="0" x2={WIDTH} y1={y(0)} y2={y(0)} strokeWidth="0.3" className="stroke-gray-600" vectorEffect="non-scaling-stroke" />
            {[2, -2].map((level) => (
              <line
                key={level}
                x1="0"
                x2={WIDTH}
                y1={y(level)}
                y2={y(level)}
                strokeWidth="0.3"
                strokeDasharray="1 1"
                className="stroke-gray-700"
                vectorEffect="non-scaling-stroke"
              />
            ))}
            <polyline
              points={path}
              fill="none"
              strokeWidth="0.8"
              className="stroke-sky-400"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Half-life</dt>
              <dd data-testid="half-life-value" className="text-gray-300">
                {report.half_life === null
                  ? "n/a"
                  : `${report.half_life.toFixed(1)} bars`}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">z-score</dt>
              <dd className="text-gray-300">{report.z_score.toFixed(2)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Long-run</dt>
              <dd className="text-gray-300">{report.long_run_price.toFixed(2)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">±2σ band</dt>
              <dd className="text-gray-300">
                {report.band_lower.toFixed(2)}–{report.band_upper.toFixed(2)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2 sm:col-span-2">
              <dt className="text-gray-500">Read</dt>
              <dd data-testid="half-life-label" className={tone(report.label)}>
                {report.label} ({labelText(report.label)})
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
