import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { DataQualityReport, DataQualityRow } from "../types";

interface Props {
  interval: string;
}

/** Coverage colour: full is green, mostly there is amber, holes are red. */
export function coverageTone(coverage: number): string {
  if (coverage >= 99.5) return "text-green-400";
  if (coverage >= 90) return "text-amber-400";
  return "text-red-400";
}

/** Badge colour per audit status. */
export function statusTone(status: DataQualityRow["status"]): string {
  if (status === "ok") return "bg-green-500/15 text-green-400";
  if (status === "degraded") return "bg-amber-500/15 text-amber-400";
  if (status === "stale") return "bg-red-500/15 text-red-400";
  return "bg-gray-700/50 text-gray-300";
}

function gapLabel(row: DataQualityRow): string {
  if (row.gap_count === 0) return "no gaps";
  return `${row.gap_count} gap${row.gap_count === 1 ? "" : "s"} · max ${Math.round(
    row.max_gap_ms / 1000,
  )}s`;
}

/**
 * Candle-grid audit for the current interval. Indicators and backtests assume
 * one bar per interval, so a hole here explains odd numbers elsewhere; the
 * table makes coverage, gaps, duplicates, and staleness checkable per symbol.
 */
export default function DataQualityPanel({ interval }: Props) {
  const [report, setReport] = useState<DataQualityReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getDataQuality(interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error
              ? cause.message
              : "failed to load the data-quality audit",
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [interval]);

  return (
    <section
      aria-label="Candle data quality"
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Data Quality ({interval})
        </h3>
        {report && (
          <span
            data-testid="quality-summary"
            className="text-xs text-gray-500"
          >
            {report.healthy} ok · {report.degraded} degraded · {report.stale}{" "}
            stale · {report.empty} empty
          </span>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
      {loading && !report && (
        <div className="flex h-20 items-center justify-center text-gray-500">
          Loading...
        </div>
      )}

      {report && report.symbols === 0 && (
        <p className="text-sm text-gray-500">
          No tracked symbols to audit for this tenant.
        </p>
      )}

      {report && report.symbols > 0 && (
        <>
          <p className="mb-2 text-xs text-gray-500">
            {report.total_missing} missing bars across {report.total_bars}{" "}
            stored · {report.symbols} symbols audited
          </p>
          <div className="overflow-x-auto">
            <table className="min-w-full text-xs">
              <thead>
                <tr className="border-b border-gray-800 text-left uppercase tracking-wider text-gray-500">
                  <th className="py-1 pr-3">Symbol</th>
                  <th className="px-2 py-1 text-right">Coverage</th>
                  <th className="px-2 py-1">Gaps</th>
                  <th className="px-2 py-1 text-right">Dupes</th>
                  <th className="px-2 py-1 text-right">Off-grid</th>
                  <th className="px-2 py-1 text-right">Zero vol</th>
                  <th className="py-1 pl-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {report.rows.map((row) => (
                  <tr
                    key={row.symbol}
                    data-testid="quality-row"
                    className="border-b border-gray-800/60 last:border-0"
                  >
                    <td className="py-1 pr-3 font-mono text-gray-200">
                      {row.symbol}
                    </td>
                    <td
                      className={`px-2 py-1 text-right font-mono ${coverageTone(row.coverage_pct)}`}
                    >
                      {row.coverage_pct.toFixed(1)}%
                    </td>
                    <td className="px-2 py-1 text-gray-400">{gapLabel(row)}</td>
                    <td className="px-2 py-1 text-right font-mono text-gray-400">
                      {row.duplicates}
                    </td>
                    <td
                      className={`px-2 py-1 text-right font-mono ${row.off_grid > 0 ? "text-amber-400" : "text-gray-400"}`}
                    >
                      {row.off_grid}
                    </td>
                    <td className="px-2 py-1 text-right font-mono text-gray-400">
                      {row.zero_volume}
                    </td>
                    <td className="py-1 pl-2">
                      <span
                        className={`rounded px-1.5 py-0.5 ${statusTone(row.status)}`}
                      >
                        {row.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-gray-500">
            Coverage is stored bars over the span from first to last. A
            ReplacingMergeTree read can repeat an open time; duplicates are
            counted, not hidden.
          </p>
        </>
      )}
    </section>
  );
}
