import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { PatternEdge, PatternStatsReport } from "../types";

interface Props {
  interval: string;
}

/** One horizon's edge as a signed percentage, or a dash with no samples. */
export function edgeText(row: PatternEdge, horizon: number): string {
  const item = row.horizons.find((entry) => entry.horizon === horizon);
  if (!item || item.edge_pct === null) return "—";
  return `${item.edge_pct >= 0 ? "+" : ""}${item.edge_pct.toFixed(2)}%`;
}

/** Win rate at the ranking horizon, or a dash with no samples. */
export function winRateText(row: PatternEdge): string {
  const item = row.horizons.find((entry) => entry.horizon === 3);
  if (!item || item.win_rate_pct === null) return "—";
  return `${item.win_rate_pct.toFixed(0)}%`;
}

function edgeTone(row: PatternEdge, horizon: number): string {
  const item = row.horizons.find((entry) => entry.horizon === horizon);
  if (!item || item.edge_pct === null) return "text-gray-600";
  return item.edge_pct >= 0 ? "text-green-400" : "text-red-400";
}

/**
 * Forward-return edge per candlestick pattern for one symbol. The table is
 * already ranked by the 3-bar edge, so the first row is the pattern that
 * paid most over this window; samples are shown because one hit is noise.
 */
export default function PatternStatsPanel({ interval }: Props) {
  const [symbolInput, setSymbolInput] = useState("BTCUSDT");
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [report, setReport] = useState<PatternStatsReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getPatternStats(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error ? cause.message : "failed to load pattern stats",
          );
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
      aria-label={`Pattern edge statistics for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Pattern edge — {symbol} ({interval})
        </h3>
        <form
          className="flex items-center gap-1"
          onSubmit={(event) => {
            event.preventDefault();
            const next = symbolInput.trim().toUpperCase();
            if (next) setSymbol(next);
          }}
        >
          <label className="text-xs text-gray-500" htmlFor="pattern-stats-symbol">
            Symbol
          </label>
          <input
            id="pattern-stats-symbol"
            value={symbolInput}
            onChange={(event) => setSymbolInput(event.target.value)}
            className="w-28 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-xs uppercase"
          />
          <button
            type="submit"
            className="rounded bg-gray-800 px-2 py-1 text-xs font-medium text-gray-400 hover:bg-gray-700"
          >
            Load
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

      {report && report.rows.length === 0 && (
        <p className="text-xs text-gray-500">
          No candlestick patterns in this window.
        </p>
      )}

      {report && report.rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="min-w-full text-xs">
            <thead>
              <tr className="border-b border-gray-800 text-left uppercase tracking-wider text-gray-500">
                <th className="py-2 pr-3">Pattern</th>
                <th className="px-3 py-2">Dir</th>
                <th className="px-3 py-2 text-right">Hits</th>
                <th className="px-3 py-2 text-right">1-bar</th>
                <th className="px-3 py-2 text-right">3-bar</th>
                <th className="px-3 py-2 text-right">5-bar</th>
                <th className="py-2 pl-3 text-right">3-bar win</th>
              </tr>
            </thead>
            <tbody>
              {report.rows.map((row) => (
                <tr
                  key={row.pattern}
                  data-testid="pattern-stat-row"
                  className="border-b border-gray-800/60 last:border-0"
                >
                  <td className="py-2 pr-3 text-gray-200">
                    {row.pattern.replaceAll("_", " ")}
                  </td>
                  <td
                    className={`px-3 py-2 ${
                      row.direction === "bullish"
                        ? "text-green-400"
                        : row.direction === "bearish"
                          ? "text-red-400"
                          : "text-amber-400"
                    }`}
                  >
                    {row.direction === "bullish"
                      ? "▲"
                      : row.direction === "bearish"
                        ? "▼"
                        : "◆"}
                  </td>
                  <td className="px-3 py-2 text-right font-mono text-gray-400">
                    {row.hits}
                  </td>
                  {report.horizons.map((horizon) => (
                    <td
                      key={horizon}
                      className={`px-3 py-2 text-right font-mono ${edgeTone(row, horizon)}`}
                    >
                      {edgeText(row, horizon)}
                    </td>
                  ))}
                  <td className="py-2 pl-3 text-right font-mono text-gray-400">
                    {winRateText(row)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-3 text-xs text-gray-500">
            Edge is the forward close-to-close return after each hit, sign-flipped
            for bearish patterns (neutral patterns keep the raw return). Rows rank
            by the 3-bar edge; a low hit count is noise, not an edge.
          </p>
        </div>
      )}
    </section>
  );
}
