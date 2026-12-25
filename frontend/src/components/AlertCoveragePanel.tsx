import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { AlertCoverageRow } from '../types';

function stamp(value: number | null): string {
  return value === null ? '—' : new Date(value).toLocaleString();
}

/** Alert rule coverage for the symbols in the user's watchlists. */
export default function AlertCoveragePanel({ symbols }: { symbols: string[] }) {
  const [rows, setRows] = useState<AlertCoverageRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (symbols.length === 0) {
      setRows([]);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getAlertCoverage(symbols.slice(0, 50))
      .then((result) => {
        if (!cancelled) setRows(result.rows);
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'failed to load alert coverage');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbols.join(',')]);

  if (symbols.length === 0) return null;

  return (
    <section aria-label="Alert coverage" className="rounded-xl border border-gray-800 bg-gray-900 p-5">
      <header className="mb-3">
        <h3 className="text-sm font-semibold text-gray-200">Alert coverage</h3>
        <p className="text-xs text-gray-500">
          Active alert rules across your watchlist symbols. Snoozed and paused rules do not currently fire.
        </p>
      </header>
      {loading && <p className="text-xs text-gray-500">Loading coverage…</p>}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {!loading && !error && rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-gray-500">
              <tr>
                <th className="py-1 pr-3 font-medium">Symbol</th>
                <th className="py-1 pr-3 font-medium">Status</th>
                <th className="py-1 pr-3 text-right font-medium">Active</th>
                <th className="py-1 pr-3 text-right font-medium">Snoozed</th>
                <th className="py-1 pr-3 text-right font-medium">Paused</th>
                <th className="py-1 pr-3 font-medium">Next snooze end</th>
                <th className="py-1 font-medium">Last trigger</th>
              </tr>
            </thead>
            <tbody className="text-gray-300">
              {rows.map((row) => (
                <tr key={row.symbol} className="border-t border-gray-800">
                  <td className="py-1 pr-3 font-mono font-medium text-gray-200">{row.symbol}</td>
                  <td className="py-1 pr-3">
                    <span
                      className={
                        row.covered
                          ? 'rounded-full bg-emerald-900/50 px-2 py-0.5 text-emerald-300'
                          : 'rounded-full bg-amber-900/50 px-2 py-0.5 text-amber-300'
                      }
                    >
                      {row.covered ? 'Covered' : 'Uncovered'}
                    </span>
                  </td>
                  <td className="py-1 pr-3 text-right font-mono">{row.active_rules}</td>
                  <td className="py-1 pr-3 text-right font-mono">{row.snoozed_rules}</td>
                  <td className="py-1 pr-3 text-right font-mono">{row.paused_rules}</td>
                  <td className="py-1 pr-3 text-gray-400">{stamp(row.next_snooze_ms)}</td>
                  <td className="py-1 text-gray-400">{stamp(row.last_trigger_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
