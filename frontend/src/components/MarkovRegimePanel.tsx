import { useEffect, useState } from "react";
import type { CSSProperties } from "react";
import { client } from "../api/client";
import type { MarkovRegimeReport, RegimeRow } from "../types";

interface Props {
  symbol: string;
  interval: string;
}

const STATES = ["down", "flat", "up"] as const;

/** The tone for a regime: red for down, gray for flat, green for up. */
export function regimeTone(state: string): string {
  if (state === "up") return "text-emerald-400";
  if (state === "down") return "text-red-400";
  return "text-gray-400";
}

/** Format a probability, or a dash when the state was never observed. */
export function probabilityText(row: RegimeRow, value: number): string {
  return row.transitions === 0 ? "–" : `${(value * 100).toFixed(0)}%`;
}

/** Duration in bars, or a dash for a regime that never ended. */
export function durationText(row: RegimeRow): string {
  return row.expected_duration === null
    ? "–"
    : `${row.expected_duration.toFixed(1)} bars`;
}

function cellStyle(row: RegimeRow, value: number): CSSProperties {
  if (row.transitions === 0) return {};
  return { backgroundColor: `rgba(167, 139, 250, ${0.08 + value * 0.5})` };
}

/**
 * The regime chain. Each matrix row is a state and each column its successor:
 * a dark diagonal means regimes persist, a uniform grid means the state says
 * nothing about the next bar. The stationary shares are the long-run mix.
 */
export default function MarkovRegimePanel({ symbol, interval }: Props) {
  const [report, setReport] = useState<MarkovRegimeReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getMarkovRegime(symbol, interval)
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((cause) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "failed to read regimes");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const rows = report ? [...report.states].sort(
    (a, b) => STATES.indexOf(a.state) - STATES.indexOf(b.state),
  ) : [];

  return (
    <section
      aria-label={`Markov regime transitions for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Markov regime transitions — {symbol} ({interval})
        </h3>
        {report && (
          <span className="text-xs text-gray-500">
            {report.returns} returns · ±{report.threshold_bps.toFixed(0)} bps band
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
          <table data-testid="regime-matrix" className="mb-3 text-xs">
            <thead>
              <tr>
                <th className="px-2 py-1 text-left font-normal text-gray-500">from</th>
                {STATES.map((state) => (
                  <th
                    key={state}
                    className={`px-2 py-1 text-right font-normal ${regimeTone(state)}`}
                  >
                    {state}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.state}>
                  <th
                    className={`px-2 py-1 text-left font-normal ${regimeTone(row.state)}`}
                  >
                    {row.state}
                  </th>
                  {[
                    { state: "down", value: row.next_down },
                    { state: "flat", value: row.next_flat },
                    { state: "up", value: row.next_up },
                  ].map((cell) => (
                    <td
                      key={cell.state}
                      className="px-2 py-1 text-right text-gray-200"
                      style={cellStyle(row, cell.value)}
                    >
                      {probabilityText(row, cell.value)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Switching rate</dt>
              <dd data-testid="regime-switching" className="text-gray-300">
                {(report.switching_rate * 100).toFixed(0)}%
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Now</dt>
              <dd className={regimeTone(report.current_state)}>
                {report.current_state}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Next</dt>
              <dd data-testid="regime-next" className="text-gray-300">
                {report.next_state} ({(report.next_state_probability * 100).toFixed(0)}%)
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-gray-500">Up duration</dt>
              <dd className="text-gray-300">
                {rows.length > 0
                  ? durationText(rows.find((row) => row.state === "up") ?? rows[0])
                  : "–"}
              </dd>
            </div>
          </dl>
        </>
      )}
    </section>
  );
}
