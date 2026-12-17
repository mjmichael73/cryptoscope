import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { ConeRow, VolatilityConeReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

const LABELS: Record<ConeRow["label"], string> = {
  calm: "Calm",
  normal: "Normal",
  elevated: "Elevated",
  extreme: "Extreme",
  insufficient: "No data",
};

/** Badge tone for a volatility label. */
export function labelColor(label: ConeRow["label"]): string {
  if (label === "calm") return "bg-green-900/40 text-green-300";
  if (label === "normal") return "bg-sky-900/40 text-sky-300";
  if (label === "elevated") return "bg-amber-900/40 text-amber-300";
  if (label === "extreme") return "bg-red-900/40 text-red-300";
  return "bg-gray-800 text-gray-400";
}

function pct(value: number | null, digits = 1): string {
  return value === null ? "—" : `${value.toFixed(digits)}%`;
}

/**
 * Realized volatility per horizon against its own history. The percentile
 * bar is the point of the panel: the absolute vol number is only meaningful
 * next to the range this symbol has produced.
 */
export default function VolatilityConePanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<VolatilityConeReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getVolatilityCone(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(
            cause instanceof Error ? cause.message : "failed to load volatility cone",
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
      aria-label={`Volatility cone for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Volatility cone — {symbol} ({interval})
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
                <th className="py-1 pr-2 font-medium">Horizon</th>
                <th className="py-1 pr-2 font-medium">Percentile</th>
                <th className="py-1 pr-2 text-right font-medium">Now</th>
                <th className="py-1 pr-2 text-right font-medium">Range</th>
                <th className="py-1 text-right font-medium">±1σ move</th>
              </tr>
            </thead>
            <tbody>
              {report.rows.map((row) => (
                <tr
                  key={row.horizon}
                  data-testid="cone-row"
                  className="border-t border-gray-800/60"
                >
                  <td className="py-1 pr-2 text-gray-400">{row.horizon} bars</td>
                  <td className="py-1 pr-2">
                    {row.percentile === null ? (
                      <span className="text-gray-500">not ranked</span>
                    ) : (
                      <span className="flex items-center gap-1">
                        <span
                          data-testid="cone-percentile-bar"
                          className="inline-block h-1.5 rounded-sm bg-violet-500/70"
                          style={{ width: `${row.percentile}%`, minWidth: 1 }}
                        />
                        <span className="text-gray-400">
                          {row.percentile.toFixed(0)}
                        </span>
                      </span>
                    )}
                    <span
                      className={`ml-1 rounded px-1 text-[10px] ${labelColor(row.label)}`}
                    >
                      {LABELS[row.label]}
                    </span>
                  </td>
                  <td className="py-1 pr-2 text-right text-gray-300">
                    {pct(row.current_vol_pct)}
                  </td>
                  <td className="py-1 pr-2 text-right text-gray-500">
                    {pct(row.min_vol_pct)} – {pct(row.max_vol_pct)}
                  </td>
                  <td className="py-1 text-right text-gray-400">
                    {pct(row.expected_move_pct)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-gray-500">
            Volatility is annualized from the interval's bar count. The
            percentile compares the latest reading with every earlier window of
            the same length; the ±1σ move is the price range one standard
            deviation covers over that horizon.
          </p>
        </div>
      )}
    </section>
  );
}
