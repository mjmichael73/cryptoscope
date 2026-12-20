import { useCallback, useEffect, useState } from 'react';
import { client } from '../api/client';
import type { Liquidation } from '../types';

/** How many forced orders the tape shows. */
export const LIQUIDATION_ROWS = 20;

interface Props {
  symbol: string;
}

function time(ts: number): string {
  return new Date(ts).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

/**
 * Recent forced orders for one symbol. A long liquidation is an exchange sell
 * (the position was sold out); a short one is an exchange buy. It is a tape of
 * what the venue reported, not an estimate from candle wicks.
 */
export default function LiquidationTape({ symbol }: Props) {
  const [rows, setRows] = useState<Liquidation[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    if (!symbol) return;
    setLoading(true);
    try {
      const response = await client.getLiquidations(symbol, LIQUIDATION_ROWS);
      setRows([...response.liquidations].reverse());
      setError('');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Liquidations unavailable');
    } finally {
      setLoading(false);
    }
  }, [symbol]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section
      aria-label={`Liquidation tape for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">Liquidations — {symbol}</h3>
        <button
          type="button"
          aria-label="Refresh liquidations"
          disabled={loading}
          onClick={() => void load()}
          className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:bg-gray-800 disabled:opacity-50"
        >
          {loading ? 'Loading…' : 'Refresh'}
        </button>
      </div>

      {error && (
        <div className="rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
          {error}
        </div>
      )}

      {!error && !loading && rows.length === 0 && (
        <p className="text-xs text-gray-500">No forced orders captured for this symbol yet.</p>
      )}

      {rows.length > 0 && (
        <ul aria-label="Recent liquidations" className="space-y-1">
          {rows.map((row) => (
            <li
              key={`${row.ts_ms}-${row.side}-${row.price}-${row.size}`}
              className="flex items-center justify-between gap-2 rounded bg-gray-800/40 px-2 py-0.5 text-xs"
            >
              <span
                className={`w-12 font-medium ${
                  row.side === 'long' ? 'text-red-400' : 'text-emerald-400'
                }`}
              >
                {row.side === 'long' ? 'Long' : 'Short'}
              </span>
              <span className="font-mono text-gray-500">{time(row.ts_ms)}</span>
              <span className="font-mono text-gray-300">{row.price.toFixed(2)}</span>
              <span className="font-mono text-gray-400">{row.size.toFixed(4)}</span>
            </li>
          ))}
        </ul>
      )}

      <p className="mt-2 text-[10px] text-gray-500">
        Newest first. Long liquidations are exchange sells, short ones are buys; a
        cascade can exceed the shown rows.
      </p>
    </section>
  );
}
