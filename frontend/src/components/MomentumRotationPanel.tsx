import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { MomentumRotationResponse } from '../types';

// Static class strings so Tailwind's scanner emits every bucket.
const HEAT_POSITIVE = [
  'bg-emerald-950/40 text-emerald-300',
  'bg-emerald-900/50 text-emerald-300',
  'bg-emerald-800/60 text-emerald-200',
  'bg-emerald-700/70 text-emerald-100',
];
const HEAT_NEGATIVE = [
  'bg-red-950/40 text-red-300',
  'bg-red-900/50 text-red-300',
  'bg-red-800/60 text-red-200',
  'bg-red-700/70 text-red-100',
];

function heatStyle(value: number | null): string {
  if (value === null) return 'bg-gray-800/40 text-gray-500';
  const bucket = Math.min(Math.floor(Math.abs(value) / 1.5), 3);
  return (value >= 0 ? HEAT_POSITIVE : HEAT_NEGATIVE)[bucket];
}

function pct(value: number | null): string {
  if (value === null) return '—';
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`;
}

/** Multi-horizon momentum heatmap, ranked by recency-weighted hourly score. */
export default function MomentumRotationPanel({ interval }: { interval: string }) {
  const [data, setData] = useState<MomentumRotationResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    client
      .getMomentumRotation(interval)
      .then((result) => {
        if (!cancelled) setData(result);
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'failed to load momentum');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [interval]);

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900/60 p-4">
      <header className="mb-3">
        <h2 className="text-sm font-semibold text-gray-200">Momentum rotation</h2>
        <p className="text-xs text-gray-500">
          1h / 24h / 7d close-to-close returns ranked by a recency-weighted hourly score.
          Blank cells mean the bounded lookback lacks enough bars for that horizon.
        </p>
      </header>
      {loading && <p className="text-xs text-gray-500">Loading momentum…</p>}
      {error && (
        <p role="alert" className="text-xs text-red-400">{error}</p>
      )}
      {!loading && !error && data && data.rows.length === 0 && (
        <p className="text-xs text-gray-500">No candle history for momentum rotation yet.</p>
      )}
      {!loading && !error && data && data.rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-gray-500">
              <tr>
                <th className="py-1 pr-3 font-medium">#</th>
                <th className="py-1 pr-3 font-medium">Symbol</th>
                <th className="py-1 pr-3 text-right font-medium">1h</th>
                <th className="py-1 pr-3 text-right font-medium">24h</th>
                <th className="py-1 pr-3 text-right font-medium">7d</th>
                <th className="py-1 pr-3 text-right font-medium">Score (%/h)</th>
                <th className="py-1 text-right font-medium">Bars</th>
              </tr>
            </thead>
            <tbody className="text-gray-300">
              {data.rows.map((row) => (
                <tr key={row.symbol} className="border-t border-gray-800">
                  <td className="py-1 pr-3 text-gray-500">{row.rank ?? '—'}</td>
                  <td className="py-1 pr-3 font-mono font-medium text-gray-200">{row.symbol}</td>
                  <td className={`py-1 pr-3 text-right font-mono ${heatStyle(row.return_1h_pct)}`}>
                    {pct(row.return_1h_pct)}
                  </td>
                  <td className={`py-1 pr-3 text-right font-mono ${heatStyle(row.return_24h_pct)}`}>
                    {pct(row.return_24h_pct)}
                  </td>
                  <td className={`py-1 pr-3 text-right font-mono ${heatStyle(row.return_7d_pct)}`}>
                    {pct(row.return_7d_pct)}
                  </td>
                  <td className="py-1 pr-3 text-right font-mono">
                    {row.score === null ? '—' : row.score.toFixed(4)}
                  </td>
                  <td className="py-1 text-right font-mono text-gray-500">{row.bars}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
