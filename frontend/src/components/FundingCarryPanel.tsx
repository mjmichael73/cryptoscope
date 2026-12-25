import { useState, type FormEvent } from 'react';
import { client } from '../api/client';
import type { FundingCarryResponse } from '../types';

function num(value: number, digits = 2): string {
  return `${value >= 0 ? '+' : ''}${value.toFixed(digits)}`;
}

/** Funding carry projection over stored samples (no order is placed). */
export default function FundingCarryPanel({ initialSymbol = 'BTCUSDT' }: { initialSymbol?: string }) {
  const [symbol, setSymbol] = useState(initialSymbol);
  const [hours, setHours] = useState('24');
  const [notional, setNotional] = useState('10000');
  const [position, setPosition] = useState<'short_perp' | 'long_perp'>('short_perp');
  const [result, setResult] = useState<FundingCarryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const simulate = async (event: FormEvent) => {
    event.preventDefault();
    setLoading(true);
    setError(null);
    try {
      setResult(
        await client.getFundingCarry(
          symbol.trim().toUpperCase(),
          Number(hours),
          Number(notional),
          position,
        ),
      );
    } catch (cause: unknown) {
      setResult(null);
      setError(cause instanceof Error ? cause.message : 'carry projection failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mt-4 border-t border-gray-800 pt-3">
      <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-400">
        Funding carry simulator
      </h3>
      <p className="mt-0.5 text-xs text-gray-500">
        Project carry from the mean of stored 8h funding samples. Short perp earns positive funding; long perp earns negative funding.
      </p>
      <form onSubmit={(e) => void simulate(e)} className="mt-2 flex flex-wrap items-end gap-2">
        <label className="text-xs text-gray-400">
          Symbol
          <input
            aria-label="Carry symbol"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            className="ml-1 w-28 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Hours
          <input
            aria-label="Carry horizon hours"
            type="number"
            min="1"
            max="720"
            value={hours}
            onChange={(e) => setHours(e.target.value)}
            className="ml-1 w-20 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Notional
          <input
            aria-label="Carry notional"
            type="number"
            min="1"
            step="any"
            value={notional}
            onChange={(e) => setNotional(e.target.value)}
            className="ml-1 w-28 rounded border border-gray-700 bg-gray-950 px-2 py-1 font-mono text-gray-200"
          />
        </label>
        <label className="text-xs text-gray-400">
          Position
          <select
            aria-label="Carry position"
            value={position}
            onChange={(e) => setPosition(e.target.value as 'short_perp' | 'long_perp')}
            className="ml-1 rounded border border-gray-700 bg-gray-950 px-2 py-1 text-gray-200"
          >
            <option value="short_perp">Short perp + spot</option>
            <option value="long_perp">Long perp</option>
          </select>
        </label>
        <button
          type="submit"
          disabled={loading}
          className="rounded border border-violet-600 px-3 py-1 text-xs text-violet-300 hover:bg-violet-900/30 disabled:opacity-50"
        >
          {loading ? 'Projecting…' : 'Project carry'}
        </button>
      </form>
      {error && <p role="alert" className="mt-2 text-xs text-red-400">{error}</p>}
      {result && (
        <dl className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
          <div>
            <dt className="text-gray-500">Projected carry</dt>
            <dd className={`font-mono ${result.projected_carry >= 0 ? 'text-green-400' : 'text-red-400'}`}>
              {num(result.projected_carry)}
            </dd>
          </div>
          <div>
            <dt className="text-gray-500">Annualized</dt>
            <dd className="font-mono text-gray-200">{num(result.annualized_funding_pct)}%</dd>
          </div>
          <div>
            <dt className="text-gray-500">Break-even move</dt>
            <dd className="font-mono text-gray-200">{num(result.break_even_move_pct)}%</dd>
          </div>
          <div>
            <dt className="text-gray-500">Sign consistency</dt>
            <dd className="font-mono text-gray-200">
              {num(result.consistency_pct, 1)}% ({result.samples_used} samples)
            </dd>
          </div>
        </dl>
      )}
    </div>
  );
}
