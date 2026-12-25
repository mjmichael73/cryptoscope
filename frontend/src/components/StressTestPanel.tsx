import { type FormEvent, useState } from 'react';
import { client } from '../api/client';
import type { PortfolioSide, PortfolioStress } from '../types';

type Pos = { symbol: string; side: PortfolioSide; quantity: number; price: number };

export default function StressTestPanel({ positions }: { positions: Pos[] }) {
  const [shock, setShock] = useState('-20');
  const [result, setResult] = useState<PortfolioStress | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (event: FormEvent) => {
    event.preventDefault();
    setLoading(true);
    setError(null);
    try {
      setResult(
        await client.stressPortfolio(
          positions.map((position) => ({
            symbol: position.symbol,
            side: position.side,
            quantity: position.quantity,
            average_cost: position.price,
          })),
          { benchmark: 'BTCUSDT', benchmark_shock_pct: Number(shock) },
        ),
      );
    } catch (reason) {
      setResult(null);
      setError(reason instanceof Error ? reason.message : 'Stress test failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <section aria-label="Portfolio stress test" className="space-y-3 rounded-lg border border-gray-800 p-4">
      <div>
        <h4 className="text-sm font-semibold text-gray-200">Stress test</h4>
        <p className="text-xs text-gray-500">
          Reprice holdings under a market-wide price shock (no orders placed).
        </p>
      </div>
      <form onSubmit={run} className="flex flex-wrap items-end gap-3">
        <div>
          <label htmlFor="stress-shock" className="mb-1 block text-xs text-gray-400">
            Market shock (%)
          </label>
          <input
            id="stress-shock"
            type="number"
            step="1"
            min={-95}
            max={95}
            value={shock}
            onChange={(event) => setShock(event.target.value)}
            className="min-h-9 w-28 rounded-lg border border-gray-700 bg-gray-800 px-2 text-sm text-gray-100"
          />
        </div>
        <button
          type="submit"
          disabled={loading || positions.length === 0 || shock.trim() === ''}
          className="min-h-9 rounded-lg bg-violet-600 px-4 text-sm font-medium text-white hover:bg-violet-500 disabled:opacity-50"
        >
          {loading ? 'Running…' : 'Run stress test'}
        </button>
      </form>
      {error && <p role="alert" className="text-xs text-rose-300">{error}</p>}
      {result && (
        <div className="space-y-3">
          <p className="font-mono text-sm text-gray-200">
            Base {result.base_market_value.toFixed(2)} → Stressed{' '}
            {result.stressed_market_value.toFixed(2)} ·{' '}
            <span className={result.pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
              {`${result.pnl >= 0 ? '+' : ''}${result.pnl.toFixed(2)} (${result.pnl_pct >= 0 ? '+' : ''}${result.pnl_pct.toFixed(2)}%)`}
            </span>
          </p>
          <div className="overflow-x-auto">
            <table aria-label="Stress impact" className="w-full text-left text-xs">
              <thead className="text-gray-500">
                <tr>
                  <th className="py-1 pr-3 font-medium">Symbol</th>
                  <th className="py-1 pr-3 font-medium">Base price</th>
                  <th className="py-1 pr-3 font-medium">Stressed price</th>
                  <th className="py-1 pr-3 font-medium">PnL</th>
                  <th className="py-1 font-medium">Weight</th>
                </tr>
              </thead>
              <tbody className="text-gray-300">
                {result.positions.map((row) => (
                  <tr key={`${row.symbol}-${row.side}`} className="border-t border-gray-800">
                    <td className="py-1 pr-3 font-mono text-gray-200">{row.symbol}</td>
                    <td className="py-1 pr-3">{row.base_price.toFixed(2)}</td>
                    <td className="py-1 pr-3">{row.shocked_price.toFixed(2)}</td>
                    <td className={`py-1 pr-3 ${row.pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                      {row.pnl >= 0 ? '+' : ''}{row.pnl.toFixed(2)}
                    </td>
                    <td className="py-1">{row.shocked_weight_pct.toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {result.missing_symbols.length > 0 && (
            <p role="status" className="text-xs text-amber-300">
              No prices for {result.missing_symbols.join(', ')}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
