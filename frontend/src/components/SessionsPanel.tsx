import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { SessionStats, SessionsReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

function pct(value: number | null, digits = 2): string {
  return value === null ? "—" : `${value.toFixed(digits)}%`;
}

function hours(row: SessionStats): string {
  return `${String(row.start_hour).padStart(2, "0")}–${String(row.end_hour).padStart(2, "0")} UTC`;
}

/**
 * One row per fixed UTC session. Volume share is drawn as a bar because the
 * absolute volume means little across sessions of different lengths, while the
 * share is directly comparable.
 */
export default function SessionsPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<SessionsReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getSessions(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load sessions");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const best = report?.best?.key ?? null;
  const worst = report?.worst?.key ?? null;

  return (
    <section
      aria-label={`Session breakdown for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Sessions — {symbol} ({interval})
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
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-gray-500">
              <tr>
                <th className="py-1 pr-2 font-medium">Session</th>
                <th className="py-1 pr-2 font-medium">Volume share</th>
                <th className="py-1 pr-2 text-right font-medium">Return</th>
                <th className="py-1 pr-2 text-right font-medium">Volatility</th>
                <th className="py-1 pr-2 text-right font-medium">Range</th>
                <th className="py-1 pr-2 text-right font-medium">VWAP</th>
                <th className="py-1 text-right font-medium">Bars</th>
              </tr>
            </thead>
            <tbody>
              {report.sessions.map((row) => (
                <tr
                  key={row.key}
                  data-testid="session-row"
                  className="border-t border-gray-800/60"
                >
                  <td className="py-1 pr-2">
                    <span className="text-gray-300">{row.label}</span>{" "}
                    <span className="text-gray-600">{hours(row)}</span>
                    {row.key === best && (
                      <span className="ml-1 rounded bg-green-900/40 px-1 text-green-300">
                        best
                      </span>
                    )}
                    {row.key === worst && (
                      <span className="ml-1 rounded bg-red-900/40 px-1 text-red-300">
                        worst
                      </span>
                    )}
                  </td>
                  <td className="py-1 pr-2">
                    <span className="flex items-center gap-1">
                      <span
                        data-testid="session-share-bar"
                        className="inline-block h-1.5 rounded-sm bg-sky-500/70"
                        style={{ width: `${Math.min(row.volume_share_pct, 100)}%`, minWidth: 1 }}
                      />
                      <span className="text-gray-400">
                        {row.volume_share_pct.toFixed(1)}%
                      </span>
                    </span>
                  </td>
                  <td
                    className={`py-1 pr-2 text-right ${
                      (row.mean_return_pct ?? 0) >= 0
                        ? "text-green-400"
                        : "text-red-400"
                    }`}
                  >
                    {pct(row.mean_return_pct)}
                  </td>
                  <td className="py-1 pr-2 text-right text-gray-400">
                    {pct(row.volatility_pct)}
                  </td>
                  <td className="py-1 pr-2 text-right text-gray-400">
                    {pct(row.range_pct)}
                  </td>
                  <td className="py-1 pr-2 text-right text-gray-400">
                    {row.vwap === null ? "—" : row.vwap.toFixed(2)}
                  </td>
                  <td className="py-1 text-right text-gray-500">{row.bars}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-gray-500">
            Fixed non-overlapping UTC windows; returns are close-to-close and
            belong to the bar that closed them.
          </p>
        </div>
      )}
    </section>
  );
}
