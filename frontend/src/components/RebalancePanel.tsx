import { useState } from 'react';
import { client } from '../api/client';
import type { RebalanceResult } from '../types';

type Pos = { symbol: string; side: 'long' | 'short'; quantity: number; price: number };

export default function RebalancePanel({ positions }: { positions: Pos[] }) {
  const [result, setResult] = useState<RebalanceResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    setLoading(true); setError(null);
    try {
      setResult(await client.rebalancePortfolio(positions, 'equal_weight'));
    } catch (e) { setError(e instanceof Error ? e.message : 'Rebalance failed'); }
    finally { setLoading(false); }
  };

  return (
    <section className="rounded-lg border border-gray-800 bg-gray-900 p-4 space-y-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-medium text-gray-300">Rebalance planner</h3>
          <p className="text-xs text-gray-500 mt-1">Equal-weight plan from current holdings (no orders placed).</p>
        </div>
        <button type="button" onClick={() => void run()} disabled={loading || positions.length === 0} className="min-h-9 rounded bg-violet-600 px-4 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50">
          {loading ? 'Planning…' : 'Plan rebalance'}
        </button>
      </div>
      {error && <p role="alert" className="text-xs text-rose-300">{error}</p>}
      {result && (
        <div className="overflow-x-auto">
          <table className="min-w-full text-xs text-gray-300">
            <thead><tr className="text-left text-gray-500"><th className="py-1 pr-3">Symbol</th><th className="py-1 pr-3">Current</th><th className="py-1 pr-3">Target</th><th className="py-1 pr-3">Delta value</th><th className="py-1">Action</th></tr></thead>
            <tbody>
              {result.rows.map((r) => (
                <tr key={r.symbol} className="border-t border-gray-800">
                  <td className="py-1 pr-3 font-mono text-gray-200">{r.symbol}</td>
                  <td className="py-1 pr-3">{(r.current_weight * 100).toFixed(2)}%</td>
                  <td className="py-1 pr-3">{(r.target_weight * 100).toFixed(2)}%</td>
                  <td className={`py-1 pr-3 ${r.delta_value >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>{r.delta_value >= 0 ? '+' : ''}{r.delta_value.toFixed(2)}</td>
                  <td className="py-1">{r.action} {r.delta_quantity !== 0 ? Math.abs(r.delta_quantity).toFixed(6) : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
