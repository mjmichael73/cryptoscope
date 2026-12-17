import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { CascadeEvent, CascadesReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

export function directionLabel(direction: CascadeEvent["direction"]): string {
  return direction === "long-liquidation" ? "Long flush" : "Short squeeze";
}

/** Tone for the measured follow-through: recoveries green, continuations red. */
export function followTone(value: number | null): string {
  if (value === null) return "text-gray-500";
  return value >= 0 ? "text-green-400" : "text-red-400";
}

function pct(value: number | null): string {
  if (value === null) return "—";
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function time(ms: number): string {
  return new Date(ms).toISOString().slice(5, 16).replace("T", " ");
}

/**
 * Clustered liquidation flushes. Follow-through is the interesting column:
 * a flush that reverses is a tradable washout, one that continues is a trend
 * marker, so it is colored by sign and left as a dash near the window edge.
 */
export default function CascadesPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<CascadesReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getCascades(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load cascades");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const newest = report ? [...report.events].reverse() : [];

  return (
    <section
      aria-label={`Liquidation cascades for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Liquidation cascades — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.long_events} long · {report.short_events} short over{" "}
            {report.bars} bars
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

      {report && newest.length === 0 && (
        <p className="text-xs text-gray-500">
          No wick-and-volume flushes in this window.
        </p>
      )}

      {report && newest.length > 0 && (
        <ul className="space-y-1">
          {newest.map((event) => (
            <li
              key={`${event.direction}-${event.start_ms}`}
              data-testid="cascade-row"
              className="flex flex-wrap items-center justify-between gap-2 rounded bg-gray-800/60 px-2 py-1 text-xs"
            >
              <span
                className={
                  event.direction === "long-liquidation"
                    ? "text-green-400"
                    : "text-red-400"
                }
              >
                {directionLabel(event.direction)}
              </span>
              <span className="text-gray-500">
                {time(event.start_ms)}
                {event.end_ms !== event.start_ms && ` – ${time(event.end_ms)}`}
              </span>
              <span className="text-gray-400">
                {event.bars} bar{event.bars === 1 ? "" : "s"} · vol{" "}
                {event.volume.toFixed(0)}
              </span>
              <span className="text-gray-400">
                wick {event.max_wick_pct.toFixed(2)}%
              </span>
              <span
                data-testid="cascade-follow"
                className={followTone(event.follow_through_pct)}
              >
                {pct(event.follow_through_pct)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
