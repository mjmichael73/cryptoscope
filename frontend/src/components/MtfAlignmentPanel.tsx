import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { MtfAlignmentReport, MtfIntervalScore } from "../types";

interface Props {
  symbol: string;
}

/** Direction glyph for one timeframe's trend. */
export function trendGlyph(trend: MtfIntervalScore["trend"]): string {
  if (trend === "up") return "▲";
  if (trend === "down") return "▼";
  return "◆";
}

/** Green for agreement with the score's sign, red against it, grey at zero. */
export function scoreTone(score: number): string {
  if (score > 0.05) return "text-green-400";
  if (score < -0.05) return "text-red-400";
  return "text-gray-400";
}

function signed(value: number): string {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}`;
}

/**
 * Cross-timeframe trend and momentum. One request scores every requested
 * interval, and the header is the duration-weighted consensus, so a single
 * conflicting minute chart does not read as disagreement with a daily trend.
 */
export default function MtfAlignmentPanel({ symbol }: Props) {
  const [report, setReport] = useState<MtfAlignmentReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getMtfAlignment(symbol)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error
              ? cause.message
              : "failed to load timeframe alignment",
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

  return (
    <section
      aria-label={`Multi-timeframe alignment for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          MTF Alignment — {symbol}
        </h3>
        {report && (
          <div className="flex items-center gap-2 text-xs">
            <span
              data-testid="mtf-consensus"
              className={`rounded px-2 py-0.5 font-medium ${
                report.consensus.label === "bullish"
                  ? "bg-green-500/15 text-green-400"
                  : report.consensus.label === "bearish"
                    ? "bg-red-500/15 text-red-400"
                    : "bg-gray-700/50 text-gray-300"
              }`}
            >
              {report.consensus.label[0].toUpperCase() +
                report.consensus.label.slice(1)}
            </span>
            <span className="text-gray-500">
              {signed(report.consensus.score)} · {report.consensus.aligned} of{" "}
              {report.consensus.total} aligned
            </span>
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

      {report && report.intervals.length === 0 && (
        <p className="text-sm text-gray-500">
          No timeframe had enough history to score.
        </p>
      )}

      {report && report.intervals.length > 0 && (
        <ul className="space-y-2">
          {report.intervals.map((row) => (
            <li
              key={row.interval}
              data-testid="mtf-row"
              className="grid grid-cols-[3rem_4.5rem_1fr_5rem] items-center gap-3 text-xs"
            >
              <span className="font-medium text-gray-300">{row.interval}</span>
              <span className={scoreTone(row.score)}>
                {trendGlyph(row.trend)} {row.trend}
              </span>
              <span className="flex items-center gap-2">
                <span className="h-1.5 w-full max-w-48 overflow-hidden rounded bg-gray-800">
                  <span
                    className={`block h-full ${
                      row.score >= 0 ? "bg-green-500" : "bg-red-500"
                    }`}
                    style={{ width: `${Math.min(Math.abs(row.score), 1) * 100}%` }}
                  />
                </span>
                <span className="w-10 text-right text-gray-400">
                  {signed(row.score)}
                </span>
              </span>
              <span className="text-right text-gray-500">
                RSI {row.rsi.toFixed(1)} · {row.momentum}
              </span>
            </li>
          ))}
        </ul>
      )}

      {report && report.intervals.length > 0 && (
        <p className="mt-2 text-xs text-gray-500">
          Longer timeframes weigh more; a series without enough bars is
          omitted rather than scored flat.
        </p>
      )}
    </section>
  );
}
