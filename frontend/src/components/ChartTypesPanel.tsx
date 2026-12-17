import { useEffect, useState } from "react";
import { client } from "../api/client";
import type { ChartTypesReport } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

type Kind = ChartTypesReport["kind"];

const KINDS: { value: Kind; label: string }[] = [
  { value: "heikin-ashi", label: "Heikin-Ashi" },
  { value: "renko", label: "Renko" },
  { value: "kagi", label: "Kagi" },
];

/**
 * Alternate chart forms for the current series. The table shows the newest
 * transformed bars, and the header reports the derived brick or reversal size
 * because those are what the shape actually depends on.
 */
export default function ChartTypesPanel({ symbol, interval }: Props) {
  const [kind, setKind] = useState<Kind>("heikin-ashi");
  const [report, setReport] = useState<ChartTypesReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getChartTypes(symbol, interval, kind)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to load chart type");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval, kind]);

  const recent = report ? report.bars.slice(-8).reverse() : [];
  const size = report?.brick_size ?? report?.reversal_size ?? null;

  return (
    <section
      aria-label={`Alternative chart types for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Chart forms — {symbol} ({interval})
        </h3>
        <label className="flex items-center gap-1 text-xs text-gray-400">
          Form
          <select
            aria-label="Chart form"
            value={kind}
            onChange={(event) => setKind(event.target.value as Kind)}
            className="rounded border border-gray-700 bg-gray-800 px-1.5 py-0.5 text-xs text-gray-200"
          >
            {KINDS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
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
          <div className="mb-3 flex flex-wrap items-center gap-3 text-xs text-gray-400">
            <span>
              {report.source_bars} source bars → {report.output_bars} output
            </span>
            {size !== null && (
              <span data-testid="chart-types-size" className="font-mono">
                step {size.toFixed(2)}
              </span>
            )}
            {report.truncated && (
              <span data-testid="chart-types-truncated" className="text-amber-400">
                truncated to the newest bars
              </span>
            )}
          </div>

          {recent.length === 0 ? (
            <p className="text-xs text-gray-500">No transformed bars in this window.</p>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="text-gray-500">
                <tr>
                  <th className="py-1 pr-2 font-medium">Time</th>
                  <th className="py-1 pr-2 text-right font-medium">Open</th>
                  <th className="py-1 pr-2 text-right font-medium">Close</th>
                  <th className="py-1 text-right font-medium">Side</th>
                </tr>
              </thead>
              <tbody>
                {recent.map((bar, index) => (
                  <tr
                    key={`${bar.open_time_ms}-${index}`}
                    data-testid="chart-types-row"
                    className="border-t border-gray-800/60"
                  >
                    <td className="py-1 pr-2 text-gray-500">
                      {new Date(bar.open_time_ms).toISOString().slice(11, 16)}
                    </td>
                    <td className="py-1 pr-2 text-right font-mono text-gray-400">
                      {bar.open.toFixed(2)}
                    </td>
                    <td className="py-1 pr-2 text-right font-mono text-gray-300">
                      {bar.close.toFixed(2)}
                    </td>
                    <td
                      className={`py-1 text-right ${
                        bar.direction === "up"
                          ? "text-green-400"
                          : bar.direction === "down"
                            ? "text-red-400"
                            : "text-gray-500"
                      }`}
                    >
                      {bar.direction ?? "avg"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}
