import { useState } from 'react';
import { client } from '../api/client';
import type { PortfolioDriftResult } from '../types';

type Pos = { symbol: string; side: 'long' | 'short'; quantity: number; price: number };

export default function DriftPanel({ positions }: { positions: Pos[] }) {
  const [result, setResult] = useState<PortfolioDriftResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async () => {
    setLoading(true); setError(null);
    try {
      setResult(await client.getPortfolioDrift(positions, 'equal_weight'));
    } catch (e) { setError(e instanceof Error ? e.message : 'Drift check failed'); }
    finally { setLoading(false); }
  };

  return (
    <section className="rounded-lg border border-gray-800 bg-gray-900 p-4 space-y-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-medium text-gray-300">Drift report</h3>
          <p className="text-xs text-gray-500 mt-1">Current vs equal-weight targets (no orders placed).</p>
        </div>
        <button type="button" onClick={() => void run()} disabled={loading || positions.length === 0} className="min-h-9 rounded bg-violet-600 px-4 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50">
          {loading ? 'Checking…' : 'Check drift'}
        </button>
      </div>
      {error && <p role="alert" className="text-xs text-rose-300">{error}</p>}
      {result && (
        <div className="space-y-2">
          <p className="text-xs text-gray-400">Max absolute drift: <span className={result.max_abs_drift_pct > 10 ? 'text-amber-400' : 'text-gray-200'}>{result.max_abs_drift_pct.toFixed(2)}%</span></p>
          <div className="overflow-x-auto">
            <table className="min-w-full text-xs text-gray-300">
              <thead><tr className="text-left text-gray-500"><th className="py-1 pr-3">Symbol</th><th className="py-1 pr-3">Current</th><th className="py-1 pr-3">Target</th><th className="py-1">Drift</th></tr></thead>
              <tbody>
                {result.rows.map((r) => (
                  <tr key={r.symbol} className="border-t border-gray-800">
                    <td className="py-1 pr-3 font-mono text-gray-200">{r.symbol}</td>
                    <td className="py-1 pr-3">{(r.current_weight * 100).toFixed(2)}%</td>
                    <td className="py-1 pr-3">{(r.target_weight * 100).toFixed(2)}%</td>
                    <td className={`py-1 ${r.drift_pct >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>{r.drift_pct >= 0 ? '+' : ''}{r.drift_pct.toFixed(2)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
