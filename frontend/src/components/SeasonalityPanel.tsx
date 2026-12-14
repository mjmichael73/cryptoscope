import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { SeasonalityReport, SeasonCell } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

const WEEKDAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** Opacity grows with the cell's mean relative to the largest one shown. */
export function cellColor(cell: SeasonCell, scale: number): string {
  if (cell.samples === 0 || cell.mean_return_pct === null) return "#1f2937";
  const intensity =
    scale > 0 ? Math.min(Math.abs(cell.mean_return_pct) / scale, 1) : 0;
  const alpha = 0.15 + intensity * 0.85;
  return cell.mean_return_pct >= 0
    ? `rgba(34, 197, 94, ${alpha.toFixed(2)})`
    : `rgba(239, 68, 68, ${alpha.toFixed(2)})`;
}

export function cellTitle(cell: SeasonCell): string {
  const when = `${WEEKDAY_LABELS[cell.weekday]} ${String(cell.hour).padStart(2, "0")}:00 UTC`;
  if (cell.samples === 0 || cell.mean_return_pct === null) return `${when} · no samples`;
  return `${when} · mean ${cell.mean_return_pct.toFixed(3)}% · median ${cell.median_return_pct?.toFixed(3)}% · ${cell.hit_rate_pct?.toFixed(0)}% up · ${cell.samples} samples`;
}

function extreme(label: string, cell: SeasonCell | null): string {
  if (!cell || cell.mean_return_pct === null) return `${label} —`;
  return `${label} ${WEEKDAY_LABELS[cell.weekday]} ${String(cell.hour).padStart(2, "0")}:00 ${cell.mean_return_pct >= 0 ? "+" : ""}${cell.mean_return_pct.toFixed(2)}%`;
}

/**
 * Weekday-hour return heatmap. Colour is the mean return of each bucket and
 * the tooltip carries its median, hit rate, and sample count, so a sparse cell
 * is visibly sparse rather than confidently flat.
 */
export default function SeasonalityPanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<SeasonalityReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getSeasonality(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load seasonality");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const scale = report
    ? Math.max(
        0,
        ...report.cells
          .filter((cell) => cell.mean_return_pct !== null)
          .map((cell) => Math.abs(cell.mean_return_pct as number)),
      )
    : 0;

  return (
    <section
      aria-label={`Seasonality for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Seasonality — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.returns} returns over {report.bars} bars · UTC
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
          <div className="mb-3 flex flex-wrap items-center gap-4 text-xs text-gray-400">
            <span>{extreme("Best", report.best_cell)}</span>
            <span>{extreme("Worst", report.worst_cell)}</span>
            <span className="ml-auto flex items-center gap-1">
              <span className="inline-block h-2 w-4 rounded-sm bg-red-500/80" />
              loss
              <span className="ml-2 inline-block h-2 w-4 rounded-sm bg-green-500/80" />
              gain
            </span>
          </div>
          <div className="space-y-1 overflow-x-auto">
            <div className="flex items-center gap-1 pl-9 text-[10px] text-gray-500">
              {Array.from({ length: 24 }, (_, hour) => (
                <span key={hour} className="w-4 text-center">
                  {hour % 3 === 0 ? hour : ""}
                </span>
              ))}
            </div>
            {WEEKDAY_LABELS.map((label, weekday) => (
              <div key={label} className="flex items-center gap-1">
                <span className="w-8 text-right text-[10px] text-gray-500">{label}</span>
                {Array.from({ length: 24 }, (_, hour) => {
                  const cell = report.cells.find(
                    (candidate) =>
                      candidate.weekday === weekday && candidate.hour === hour,
                  );
                  if (!cell) return null;
                  return (
                    <span
                      key={hour}
                      data-testid="seasonality-cell"
                      title={cellTitle(cell)}
                      className="inline-block h-4 w-4 rounded-sm"
                      style={{ backgroundColor: cellColor(cell, scale) }}
                    />
                  );
                })}
              </div>
            ))}
          </div>
          <p className="mt-2 text-xs text-gray-500">
            Hover a cell for its mean, median, hit rate, and samples. Empty
            buckets are grey, not zero.
          </p>
        </>
      )}
    </section>
  );
}
