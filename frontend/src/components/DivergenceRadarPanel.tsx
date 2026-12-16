import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { DivergenceKind, DivergenceRadarReport } from "../types";

interface Props {
  interval: string;
}

/** Human label for the divergence vocabulary. */
export function kindLabel(kind: DivergenceKind): string {
  const [direction, shape] = kind.split("_");
  return `${direction[0].toUpperCase()}${direction.slice(1)} ${shape}`;
}

/** Green for bullish, red for bearish; used for chips and text alike. */
export function directionTone(direction: "bullish" | "bearish"): string {
  return direction === "bullish"
    ? "bg-green-500/15 text-green-400"
    : "bg-red-500/15 text-red-400";
}

/**
 * Cross-symbol RSI divergence radar. One request scans every tracked symbol
 * and keeps its newest confirmed divergence, so the list answers "where is
 * momentum disagreeing with price right now" without opening a chart.
 */
export default function DivergenceRadarPanel({ interval }: Props) {
  const [report, setReport] = useState<DivergenceRadarReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getDivergences(interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error
              ? cause.message
              : "failed to load the divergence radar",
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
      aria-label="RSI divergence radar"
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Divergence Radar ({interval})
        </h3>
        {report && (
          <div className="flex items-center gap-2 text-xs">
            <span
              data-testid="radar-bullish"
              className="rounded bg-green-500/15 px-2 py-0.5 text-green-400"
            >
              {report.bullish} bullish
            </span>
            <span
              data-testid="radar-bearish"
              className="rounded bg-red-500/15 px-2 py-0.5 text-red-400"
            >
              {report.bearish} bearish
            </span>
            <span className="text-gray-500">{report.scanned} scanned</span>
          </div>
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

      {report && report.rows.length === 0 && (
        <p className="text-sm text-gray-500">
          No confirmed divergence right now across the tracked symbols.
        </p>
      )}

      {report && report.rows.length > 0 && (
        <ul className="space-y-1">
          {report.rows.map((row) => (
            <li
              key={row.symbol}
              data-testid="radar-row"
              className="grid grid-cols-[6rem_8rem_1fr_4.5rem_5rem] items-center gap-2 rounded px-2 py-1 text-xs odd:bg-gray-950/40"
            >
              <span className="font-medium text-gray-200">{row.symbol}</span>
              <span
                className={`w-fit rounded px-1.5 py-0.5 ${directionTone(row.direction)}`}
              >
                {kindLabel(row.kind)}
              </span>
              <span className="truncate text-gray-500">
                price {row.price_delta >= 0 ? "+" : ""}
                {row.price_delta} · RSI {row.rsi_delta >= 0 ? "+" : ""}
                {row.rsi_delta} ({row.rsi.toFixed(1)})
              </span>
              <span className="text-right font-medium text-gray-300">
                {row.strength.toFixed(1)}
              </span>
              <span className="text-right text-gray-500">
                {row.bars_ago} bar{row.bars_ago === 1 ? "" : "s"} ago
              </span>
            </li>
          ))}
        </ul>
      )}

      {report && report.rows.length > 0 && (
        <p className="mt-2 text-xs text-gray-500">
          Strength combines the RSI gap with recency; only confirmed pivots
          count, so the newest bars cannot create a hit that a later bar would
          invalidate.
        </p>
      )}
    </section>
  );
}
