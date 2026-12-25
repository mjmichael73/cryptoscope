import { useEffect, useMemo, useState } from 'react';
import { client } from '../api/client';
import type { CorrelationPair, CorrelationSnapshot } from '../types';

/** Matrix columns drawn before the table is truncated; the ranking shows every symbol. */
export const MATRIX_SYMBOLS = 10;

interface Props {
  interval: string;
  days: number;
}

function pct(value: number | null): string {
  if (value === null) return '—';
  const sign = value >= 0 ? '+' : '';
  return `${sign}${value.toFixed(2)}%`;
}

function cellStyle(value: number | null): { backgroundColor: string; color: string } {
  if (value === null) return { backgroundColor: '#1f2937', color: '#6b7280' };
  const alpha = Math.min(0.85, Math.abs(value) * 0.85 + 0.12);
  return {
    backgroundColor:
      value >= 0 ? `rgba(16, 185, 129, ${alpha})` : `rgba(239, 68, 68, ${alpha})`,
    color: '#f9fafb',
  };
}

/**
 * Correlation matrix and relative-strength ranking for the screener window.
 * Correlations are Pearson coefficients of aligned log returns; excess return
 * is the symbol's window return minus the benchmark's, in percentage points.
 */
export default function CorrelationPanel({ interval, days }: Props) {
  const [snapshot, setSnapshot] = useState<CorrelationSnapshot | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const result = await client.getCorrelation(interval, days);
        if (cancelled) return;
        setSnapshot(result);
        setError('');
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Correlation unavailable');
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [interval, days]);

  // The API sends the upper triangle; mirror it so every cell lookup works.
  const pairs = useMemo(() => {
    const map = new Map<string, CorrelationPair>();
    for (const pair of snapshot?.pairs ?? []) {
      map.set(`${pair.a}|${pair.b}`, pair);
      map.set(`${pair.b}|${pair.a}`, pair);
    }
    return map;
  }, [snapshot]);

  const symbols = (snapshot?.symbols ?? []).slice(0, MATRIX_SYMBOLS);
  // Singletons carry no co-movement information, so only real groups render.
  const clusters = (snapshot?.clusters ?? []).filter((members) => members.length > 1);
  const ranked = [...(snapshot?.relative_strength ?? [])].sort(
    (left, right) =>
      (right.excess_pct ?? Number.NEGATIVE_INFINITY) -
      (left.excess_pct ?? Number.NEGATIVE_INFINITY),
  );
  const maxAbsExcess = Math.max(...ranked.map((row) => Math.abs(row.excess_pct ?? 0)), 0);

  return (
    <section
      aria-label="Correlation and relative strength"
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Correlation & relative strength
        </h3>
        <div className="flex items-center gap-2">
          {snapshot && (
            <span className="text-xs text-gray-500">
              {snapshot.symbols.length} symbols · benchmark {snapshot.benchmark} · {snapshot.min_bars}+ shared bars per pair
            </span>
          )}
          <button type="button" className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
            void client.exportCorrelation(interval, days, snapshot?.benchmark ?? 'BTCUSDT', snapshot?.min_bars ?? 20, 'csv').then((blob) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'correlation.csv'; a.click(); URL.revokeObjectURL(url); });
          }}>Export CSV</button>
          <button type="button" className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:border-violet-500" onClick={() => {
            void client.exportCorrelation(interval, days, snapshot?.benchmark ?? 'BTCUSDT', snapshot?.min_bars ?? 20, 'json').then((blob) => { const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = 'correlation.json'; a.click(); URL.revokeObjectURL(url); });
          }}>Export JSON</button>
        </div>
      </div>

      {error && (
        <div className="rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
          {error}
        </div>
      )}

      {!snapshot && !error && (
        <p className="text-xs text-gray-500">Loading correlations...</p>
      )}

      {snapshot && snapshot.symbols.length === 0 && (
        <p className="text-xs text-gray-500">No symbols with candles in this window.</p>
      )}

      {snapshot && symbols.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="overflow-x-auto">
            <table className="text-[10px]">
              <thead>
                <tr>
                  <th className="p-1 text-left text-gray-500"> </th>
                  {symbols.map((symbol) => (
                    <th key={symbol} className="p-1 font-mono text-gray-400">
                      {symbol.replace('USDT', '')}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {symbols.map((rowSymbol) => (
                  <tr key={rowSymbol}>
                    <th className="p-1 text-left font-mono text-gray-400">
                      {rowSymbol.replace('USDT', '')}
                    </th>
                    {symbols.map((columnSymbol) => {
                      const value =
                        pairs.get(`${rowSymbol}|${columnSymbol}`)?.correlation ?? null;
                      return (
                        <td
                          key={columnSymbol}
                          className="p-1 text-center font-mono"
                          style={cellStyle(value)}
                          title={`${rowSymbol} / ${columnSymbol}`}
                        >
                          {value === null ? '—' : value.toFixed(2)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            {snapshot.symbols.length > MATRIX_SYMBOLS && (
              <p className="mt-1 text-[10px] text-gray-500">
                Showing {MATRIX_SYMBOLS} of {snapshot.symbols.length} symbols.
              </p>
            )}
          </div>

          <div>
            <h4 className="mb-1 text-xs font-medium text-gray-400">
              Relative strength vs {snapshot.benchmark}
            </h4>
            <ul className="max-h-56 space-y-1 overflow-y-auto">
              {ranked.map((row) => (
                <li key={row.symbol} className="flex items-center gap-2 text-[10px]">
                  <span className="w-20 shrink-0 truncate font-mono text-gray-300">
                    {row.symbol}
                  </span>
                  <div className="relative h-1.5 flex-1 rounded-sm bg-gray-800/40">
                    <div
                      className={`absolute inset-y-0 rounded-sm ${
                        (row.excess_pct ?? 0) >= 0 ? 'left-1/2 bg-emerald-600' : 'right-1/2 bg-red-700'
                      }`}
                      style={{
                        width: `${maxAbsExcess > 0 ? (Math.abs(row.excess_pct ?? 0) / maxAbsExcess) * 50 : 0}%`,
                      }}
                    />
                  </div>
                  <span
                    className={`w-14 shrink-0 text-right font-mono ${
                      (row.excess_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-red-400'
                    }`}
                  >
                    {pct(row.excess_pct)}
                  </span>
                  <span className="w-14 shrink-0 text-right font-mono text-gray-500">
                    {pct(row.return_pct)}
                  </span>
                </li>
              ))}
            </ul>
            <p className="mt-1 text-[10px] text-gray-500">
              Right column is each symbol's window return; the coloured column is
              the excess over the benchmark (pp).
            </p>
          </div>
        </div>
      )}

      {clusters.length > 0 && (
        <div className="mt-3">
          <h4 className="mb-1 text-xs font-medium text-gray-400">Co-movement clusters</h4>
          <ul className="flex flex-wrap gap-1">
            {clusters.map((members) => (
              <li
                key={members.join('|')}
                aria-label={`cluster ${members.join(' ')}`}
                className="rounded bg-gray-800/60 px-2 py-0.5 font-mono text-[10px] text-gray-300"
              >
                {members.join(' · ')}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-[10px] text-gray-500">
            Symbols whose aligned log returns correlate at 0.70 or above; a symbol
            can belong to only one group.
          </p>
        </div>
      )}
    </section>
  );
}
