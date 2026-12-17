import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { GarchReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

/** How long a shock sticks: persistence is alpha + beta. */
export function persistenceLabel(persistence: number): string {
  if (persistence >= 0.9) return "sticky";
  if (persistence >= 0.5) return "moderate";
  return "fast-decaying";
}

const WIDTH = 100;
const HEIGHT = 32;
const PAD = 2;

function path(values: number[]): string {
  if (values.length === 0) return "";
  const low = Math.min(...values);
  const high = Math.max(...values);
  const span = high - low || 1;
  return values
    .map((value, index) => {
      const x =
        values.length === 1 ? WIDTH / 2 : (index / (values.length - 1)) * WIDTH;
      const y = HEIGHT - PAD - ((value - low) / span) * (HEIGHT - 2 * PAD);
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
}

function vol(value: number): string {
  return `${value.toFixed(2)}%`;
}

/**
 * GARCH(1,1) fit. The interesting numbers are the persistence and the gap
 * between the latest conditional volatility and the long-run level: a high
 * persistence means the forecast decays slowly, so a vol spike stays priced.
 */
export default function GarchPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<GarchReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getGarch(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to fit GARCH");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  return (
    <section
      aria-label={`GARCH volatility forecast for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          GARCH(1,1) volatility forecast — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.returns} returns · persistence {report.persistence.toFixed(2)} (
            {persistenceLabel(report.persistence)})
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
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            className="mb-3 h-14 w-full"
            role="img"
            aria-label="volatility forecast path"
          >
            <polyline
              data-testid="garch-forecast"
              points={path(report.forecast)}
              fill="none"
              strokeWidth="0.8"
              className="stroke-amber-400"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Persistence</dt>
              <dd data-testid="garch-persistence" className="text-gray-300">
                {report.persistence.toFixed(2)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">α / β</dt>
              <dd className="text-gray-300">
                {report.alpha.toFixed(2)} / {report.beta.toFixed(2)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Latest vol</dt>
              <dd className="text-gray-300">{vol(report.latest_vol)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Long-run vol</dt>
              <dd className="text-gray-300">{vol(report.long_run_vol)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Terminal</dt>
              <dd className="text-gray-300">
                {vol(report.terminal_vol)} in {report.horizon} bars
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
