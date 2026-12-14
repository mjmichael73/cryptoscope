import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { OrderFlow } from '../types';

/** How many recent bars the delta strip draws. */
export const DELTA_BARS_SHOWN = 60;

interface Props {
  symbol: string;
  interval: string;
}

/**
 * Order-flow panel: the taker split of each bar as a delta strip, the running
 * cumulative delta, and the divergence markers the query service computes.
 * Positive delta bars are taker buying, negative ones taker selling.
 */
export default function OrderFlowPanel({ symbol, interval }: Props) {
  const [flow, setFlow] = useState<OrderFlow | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const result = await client.getOrderFlow(symbol, interval);
        if (cancelled) return;
        setFlow(result);
        setError('');
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Order flow unavailable');
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [symbol, interval]);

  const rows = flow?.rows.slice(-DELTA_BARS_SHOWN) ?? [];
  const maxAbsDelta = Math.max(...rows.map((row) => Math.abs(row.delta)), 0);
  const latest = flow?.rows[flow.rows.length - 1];

  return (
    <section
      aria-label={`Order flow for ${symbol}`}
      className="rounded-lg border border-gray-800 bg-gray-900 p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium text-gray-300">
          Order flow — {symbol} ({interval})
        </h3>
        {flow && (
          <span className="text-xs text-gray-500">
            total delta{' '}
            <span className={flow.total_delta >= 0 ? 'text-emerald-400' : 'text-red-400'}>
              {flow.total_delta.toFixed(2)}
            </span>{' '}
            · buy {flow.buy_volume.toFixed(2)} / sell {flow.sell_volume.toFixed(2)}
          </span>
        )}
      </div>

      {error && (
        <div className="rounded border border-red-800 bg-red-900/20 p-2 text-xs text-red-400">
          {error}
        </div>
      )}

      {!flow && !error && <p className="text-xs text-gray-500">No order flow yet.</p>}

      {flow && flow.rows.length === 0 && (
        <p className="text-xs text-gray-500">No candles in this range.</p>
      )}

      {flow && rows.length > 0 && (
        <>
          <div
            className="flex h-24 items-center gap-px"
            role="img"
            aria-label="Per-bar taker delta, newest last"
          >
            {rows.map((row) => (
              <div
                key={row.open_time_ms}
                className={`flex-1 rounded-sm ${row.delta >= 0 ? 'bg-emerald-700' : 'bg-red-700'}`}
                style={{
                  height: `${maxAbsDelta > 0 ? Math.max(2, (Math.abs(row.delta) / maxAbsDelta) * 100) : 2}%`,
                  alignSelf: row.delta >= 0 ? 'flex-end' : 'flex-start',
                }}
                title={`${new Date(row.open_time_ms).toISOString()} Δ ${row.delta.toFixed(2)}`}
              />
            ))}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-gray-400">
            <span>
              CVD{' '}
              <span className="font-mono text-gray-300">
                {latest ? latest.cumulative_delta.toFixed(2) : '0.00'}
              </span>
            </span>
            <span className="text-emerald-400">▲ {flow.bullish_divergences} bullish</span>
            <span className="text-red-400">▼ {flow.bearish_divergences} bearish</span>
            <span className="text-gray-500">divergences (price vs cumulative delta)</span>
          </div>
        </>
      )}
    </section>
  );
}
