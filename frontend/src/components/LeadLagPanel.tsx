import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { client } from "../api/client";
import type { LeadLagReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

export function directionLabel(direction: LeadLagReport["direction"]): string {
  if (direction === "symbol leads") return "A leads";
  if (direction === "symbol_b leads") return "B leads";
  return "Synchronous";
}

const WIDTH = 100;
const HEIGHT = 30;
const CENTER = HEIGHT / 2;
const MAX_BAR = HEIGHT / 2 - 2;

function signed(lag: number): string {
  return `${lag >= 0 ? "+" : ""}${lag}`;
}

const DEFAULT_LEG = "ETHUSDT";

/**
 * Cross-correlation profile of the charted symbol against a second leg.
 * Bars above the axis are lags where the first symbol leads, below where it
 * lags; the strongest one is highlighted, and the zero-lag value is the
 * baseline it has to beat to count as a lead rather than co-movement.
 */
export default function LeadLagPanel({ symbol, interval }: Props) {
  const [leg, setLeg] = useState(DEFAULT_LEG);
  const [committed, setCommitted] = useState(DEFAULT_LEG);
  const [report, setReport] = useState<LeadLagReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getLeadLag(symbol, committed, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to scan lead-lag");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, committed, interval]);

  function scan(event: FormEvent) {
    event.preventDefault();
    setCommitted(leg.trim().toUpperCase() || DEFAULT_LEG);
  }

  const slot = report ? WIDTH / report.profile.length : WIDTH;

  return (
    <section
      aria-label={`Lead-lag scan for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Lead-lag — {symbol} vs {committed} ({interval})
        </h3>
        <form onSubmit={scan} className="flex items-center gap-2">
          <input
            aria-label="second leg"
            value={leg}
            onChange={(event) => setLeg(event.target.value)}
            className="w-28 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-xs text-gray-200"
          />
          <button
            type="submit"
            className="rounded bg-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-600"
          >
            Scan
          </button>
        </form>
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
            data-testid="leadlag-profile"
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            preserveAspectRatio="none"
            className="mb-2 h-16 w-full"
            role="img"
            aria-label="lag correlation profile"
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
            {report.profile.map((row, index) => {
              const height = row.correlation * MAX_BAR;
              return (
                <rect
                  key={row.lag}
                  x={index * slot + slot * 0.2}
                  y={height >= 0 ? CENTER - height : CENTER}
                  width={slot * 0.6}
                  height={Math.abs(height)}
                  className={
                    row.lag === report.best_lag
                      ? "fill-amber-400"
                      : row.correlation >= 0
                        ? "fill-blue-500/60"
                        : "fill-red-500/60"
                  }
                />
              );
            })}
          </svg>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Direction</dt>
              <dd data-testid="leadlag-best" className="text-amber-400">
                {directionLabel(report.direction)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Peak</dt>
              <dd className="text-gray-300">
                best lag {signed(report.best_lag)} at {report.best_corr.toFixed(2)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Baseline</dt>
              <dd className="text-gray-300">
                zero-lag {report.zero_lag_corr.toFixed(2)}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Pairs</dt>
              <dd className="text-gray-300">{report.returns} returns</dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
