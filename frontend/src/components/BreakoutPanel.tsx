import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { BreakoutReport } from '../types';

function fmtPct(value: number | null): string {
  if (value === null) return '—';
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`;
}

export default function BreakoutPanel({ interval }: { interval: string }) {
  const [data, setData] = useState<BreakoutReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lookback, setLookback] = useState(20);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getBreakouts(interval, lookback)
      .then((result) => { if (!cancelled) setData(result); })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'failed to load breakouts');
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [interval, lookback]);

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900/60 p-4">
      <header className="mb-3 flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-gray-200">Breakout scanner</h2>
          <p className="text-xs text-gray-500">
            Symbols whose latest close broke above the previous {lookback}-bar high or below the low.
          </p>
        </div>
        <label className="text-xs text-gray-400">
          Lookback
          <select
            aria-label="Breakout lookback"
            className="ml-2 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-xs"
            value={lookback}
            onChange={(e) => setLookback(Number(e.target.value))}
          >
            {[10, 20, 50, 100].map((n) => <option key={n} value={n}>{n} bars</option>)}
          </select>
        </label>
      </header>
      {loading && <p className="text-xs text-gray-500">Loading breakouts…</p>}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {!loading && !error && data && data.rows.length === 0 && (
        <p className="text-xs text-gray-500">No candle history for breakouts yet.</p>
      )}
      {!loading && !error && data && data.rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-gray-500">
              <tr>
                <th className="py-1 pr-3 font-medium">Symbol</th>
                <th className="py-1 pr-3 font-medium">Direction</th>
                <th className="py-1 pr-3 text-right font-medium">Close</th>
                <th className="py-1 pr-3 text-right font-medium">Level</th>
                <th className="py-1 pr-3 text-right font-medium">Magnitude</th>
                <th className="py-1 text-right font-medium">Bars</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row) => (
                <tr key={row.symbol} className="border-t border-gray-800/80">
                  <td className="py-1.5 pr-3 font-mono text-gray-200">{row.symbol}</td>
                  <td className={`py-1.5 pr-3 font-medium ${row.direction === 'up' ? 'text-emerald-300' : row.direction === 'down' ? 'text-red-300' : 'text-gray-500'}`}>
                    {row.direction === 'up' ? '▲ up' : row.direction === 'down' ? '▼ down' : '—'}
                  </td>
                  <td className="py-1.5 pr-3 text-right font-mono text-gray-300">{row.close.toFixed(2)}</td>
                  <td className="py-1.5 pr-3 text-right font-mono text-gray-400">{row.level === null ? '—' : row.level.toFixed(2)}</td>
                  <td className={`py-1.5 pr-3 text-right font-mono ${row.direction === 'up' ? 'text-emerald-300' : row.direction === 'down' ? 'text-red-300' : 'text-gray-500'}`}>
                    {fmtPct(row.magnitude_pct)}
                  </td>
                  <td className="py-1.5 text-right text-gray-500">{row.bars}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
