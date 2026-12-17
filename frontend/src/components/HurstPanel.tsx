import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { HurstReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

const LABELS: Record<HurstReport["classification"], string> = {
  trending: "Persistent (trending)",
  random: "Random walk",
  "mean-reverting": "Anti-persistent (mean-reverting)",
  insufficient: "Not enough data",
};

/** Badge tone for a classification: green persists, amber chops, gray unknown. */
export function classificationColor(
  classification: HurstReport["classification"],
): string {
  if (classification === "trending") return "bg-green-900/40 text-green-300";
  if (classification === "mean-reverting") return "bg-amber-900/40 text-amber-300";
  if (classification === "random") return "bg-sky-900/40 text-sky-300";
  return "bg-gray-800 text-gray-400";
}

/**
 * Hurst exponent for the current series. Above 0.5 moves tend to continue,
 * below 0.5 they tend to reverse, and near 0.5 the series is a random walk,
 * so the panel leads with the label rather than the raw number.
 */
export default function HurstPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<HurstReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getHurst(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load persistence");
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
      aria-label={`Persistence gauge for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Persistence — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.returns} returns over {report.bars} bars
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
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <span data-testid="hurst-estimate" className="font-mono text-2xl text-gray-200">
              {report.hurst === null ? "H = —" : `H = ${report.hurst.toFixed(3)}`}
            </span>
            <span
              data-testid="hurst-classification"
              className={`rounded px-1.5 py-0.5 text-xs ${classificationColor(report.classification)}`}
            >
              {LABELS[report.classification]}
            </span>
            {report.r_squared !== null && (
              <span className="text-xs text-gray-500">
                fit R² {report.r_squared.toFixed(2)}
              </span>
            )}
          </div>

          {report.points.length === 0 ? (
            <p className="text-xs text-gray-500">
              Not enough usable lags in this window; widen the range or the lag bounds.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-gray-500">
                  <tr>
                    <th className="py-1 pr-2 font-medium">Lag</th>
                    <th className="py-1 pr-2 font-medium">R/S</th>
                    <th className="py-1 text-right font-medium">Chunks</th>
                  </tr>
                </thead>
                <tbody>
                  {report.points.map((point) => (
                    <tr
                      key={point.lag}
                      data-testid="hurst-point-row"
                      className="border-t border-gray-800/60"
                    >
                      <td className="py-1 pr-2 font-mono text-gray-400">{point.lag}</td>
                      <td className="py-1 pr-2">
                        <span className="flex items-center gap-1">
                          <span
                            className="inline-block h-1.5 rounded-sm bg-violet-500/70"
                            style={{
                              width: `${Math.min(point.mean_rs * 10, 100)}%`,
                              minWidth: 1,
                            }}
                          />
                          <span className="text-gray-400">{point.mean_rs.toFixed(2)}</span>
                        </span>
                      </td>
                      <td className="py-1 text-right text-gray-500">{point.chunks}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <p className="mt-2 text-xs text-gray-500">
            Rescaled-range estimate: above 0.5 increments reinforce each other
            (trend-following tends to work), below 0.5 they cancel (mean-reversion
            tends to work), near 0.5 the series is indistinguishable from a random
            walk. It describes this window; it does not predict the next one.
          </p>
        </>
      )}
    </section>
  );
}
