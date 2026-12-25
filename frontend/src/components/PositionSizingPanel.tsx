import { useState, type FormEvent } from 'react';
import { client } from '../api/client';
import type { PositionSizingResponse } from '../types';

function num(value: number, digits = 4): string {
  return value.toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/** ATR-based paper position sizing calculator (stateless, no orders placed). */
export default function PositionSizingPanel() {
  const [symbol, setSymbol] = useState('BTCUSDT');
  const [equity, setEquity] = useState('10000');
  const [riskPct, setRiskPct] = useState('1');
  const [atrMultiple, setAtrMultiple] = useState('2');
  const [notionalCapPct, setNotionalCapPct] = useState('');
  const [side, setSide] = useState<'long' | 'short'>('long');
  const [result, setResult] = useState<PositionSizingResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const calculate = async (event: FormEvent) => {
    event.preventDefault();
    setLoading(true);
    setError(null);
    try {
      setResult(
        await client.positionSizing({
          symbol: symbol.trim().toUpperCase(),
          equity: Number(equity),
          risk_pct: Number(riskPct),
          atr_multiple: Number(atrMultiple),
          max_notional_pct: notionalCapPct ? Number(notionalCapPct) : undefined,
          side,
        }),
      );
    } catch (cause: unknown) {
      setResult(null);
      setError(cause instanceof Error ? cause.message : 'sizing failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900/60 p-4">
      <header className="mb-3">
        <h2 className="text-sm font-semibold text-gray-200">Position sizing</h2>
        <p className="text-xs text-gray-500">
          Size a paper position from ATR volatility and an equity risk budget. No order is placed.
        </p>
      </header>
      <form onSubmit={(e) => void calculate(e)} className="flex flex-wrap items-end gap-2">
        <label className="text-xs text-gray-400">
          Symbol
          <input
            aria-label="Sizing symbol"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            className="ml-1 w-28 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Equity
          <input
            aria-label="Account equity"
            type="number"
            min="1"
            step="any"
            value={equity}
            onChange={(e) => setEquity(e.target.value)}
            className="ml-1 w-28 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Risk %
          <input
            aria-label="Risk percent"
            type="number"
            min="0.01"
            max="100"
            step="any"
            value={riskPct}
            onChange={(e) => setRiskPct(e.target.value)}
            className="ml-1 w-20 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          ATR ×
          <input
            aria-label="ATR multiple"
            type="number"
            min="0.1"
            max="10"
            step="any"
            value={atrMultiple}
            onChange={(e) => setAtrMultiple(e.target.value)}
            className="ml-1 w-20 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Notional cap %
          <input
            aria-label="Notional cap percent"
            type="number"
            min="1"
            max="100"
            step="any"
            value={notionalCapPct}
            placeholder="none"
            onChange={(e) => setNotionalCapPct(e.target.value)}
            className="ml-1 w-24 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Side
          <select
            aria-label="Position side"
            value={side}
            onChange={(e) => setSide(e.target.value as 'long' | 'short')}
            className="ml-1 rounded border border-gray-700 bg-gray-950 px-2 py-1 text-gray-200"
          >
            <option value="long">Long</option>
            <option value="short">Short</option>
          </select>
        </label>
        <button
          type="submit"
          disabled={loading}
          className="rounded border border-violet-600 px-3 py-1 text-xs text-violet-300 hover:bg-violet-900/30 disabled:opacity-50"
        >
          {loading ? 'Calculating…' : 'Calculate'}
        </button>
      </form>
      {error && <p role="alert" className="mt-2 text-xs text-red-400">{error}</p>}
      {result && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-gray-500">
              <tr>
                <th className="py-1 pr-3 font-medium">Qty</th>
                <th className="py-1 pr-3 font-medium">Notional</th>
                <th className="py-1 pr-3 font-medium">Risk</th>
                <th className="py-1 pr-3 font-medium">Stop ({result.stop_source})</th>
                <th className="py-1 pr-3 font-medium">1R</th>
                <th className="py-1 pr-3 font-medium">2R</th>
                <th className="py-1 font-medium">3R</th>
              </tr>
            </thead>
            <tbody className="font-mono text-gray-300">
              <tr className="border-t border-gray-800">
                <td className="py-1 pr-3">{num(result.quantity, 6)}</td>
                <td className="py-1 pr-3">{num(result.notional, 2)}</td>
                <td className="py-1 pr-3">
                  {num(result.risk_amount, 2)}
                  {result.capped && <span className="ml-1 text-amber-400">(capped)</span>}
                </td>
                <td className="py-1 pr-3">
                  {num(result.stop_price, 2)} ({num(result.stop_distance_pct, 2)}%)
                </td>
                {result.targets.map((target) => (
                  <td key={target.r_multiple} className="py-1 pr-3">
                    {num(target.price, 2)}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
