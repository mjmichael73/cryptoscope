import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { RiskReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

function pct(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(2)}%`;
}

function ratio(value: number | null): string {
  return value === null ? "—" : value.toFixed(2);
}

function time(ms: number): string {
  return new Date(ms).toLocaleString();
}

/**
 * Risk summary for the current series: how much it returned, how much it
 * moved, how the ratios look, how bad the tail was, and where the largest
 * peak-to-trough falls happened.
 */
export default function RiskPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<RiskReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getRisk(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load risk");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const metrics = report
    ? [
        { label: "Total return", value: pct(report.total_return_pct) },
        { label: "Annualized volatility", value: pct(report.annualized_volatility_pct) },
        { label: "Sharpe", value: ratio(report.sharpe) },
        { label: "Sortino", value: ratio(report.sortino) },
        { label: "Max drawdown", value: pct(report.max_drawdown_pct) },
        { label: "Current drawdown", value: pct(report.current_drawdown_pct) },
        { label: "VaR 95", value: pct(report.var_95_pct) },
        { label: "Expected shortfall 95", value: pct(report.expected_shortfall_95_pct) },
        { label: "Win rate", value: pct(report.win_rate_pct) },
        { label: "Best bar", value: pct(report.best_bar_pct) },
        { label: "Worst bar", value: pct(report.worst_bar_pct) },
      ]
    : [];

  return (
    <section
      aria-label={`Risk report for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Risk — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.bars} bars · annualized by the interval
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
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {metrics.map((metric) => (
              <div key={metric.label} className="rounded border border-gray-800 p-3">
                <dt className="text-xs text-gray-500">{metric.label}</dt>
                <dd className="mt-1 font-mono text-sm text-gray-100">{metric.value}</dd>
              </div>
            ))}
          </dl>
          {report.drawdowns.length === 0 ? (
            <p className="mt-3 text-xs text-gray-500">
              No drawdowns in this window.
            </p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-gray-500">
                  <tr>
                    <th className="py-1 pr-4 font-medium">Peak</th>
                    <th className="py-1 pr-4 font-medium">Trough</th>
                    <th className="py-1 pr-4 font-medium">Depth</th>
                    <th className="py-1 font-medium">Recovered</th>
                  </tr>
                </thead>
                <tbody className="text-gray-300">
                  {report.drawdowns.map((episode) => (
                    <tr key={`${episode.peak_ms}-${episode.trough_ms}`}>
                      <td className="py-1 pr-4">{time(episode.peak_ms)}</td>
                      <td className="py-1 pr-4">{time(episode.trough_ms)}</td>
                      <td className="py-1 pr-4 font-mono">
                        {episode.drawdown_pct.toFixed(2)}%
                      </td>
                      <td className="py-1">
                        {episode.recovery_ms === null ? "Open" : time(episode.recovery_ms)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
