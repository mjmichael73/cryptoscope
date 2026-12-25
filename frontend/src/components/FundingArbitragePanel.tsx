import { useEffect, useState } from 'react';
import { client } from '../api/client';
import type { DerivativeSample } from '../types';
import FundingCarryPanel from './FundingCarryPanel';

function pct(value: number): string {
  const sign = value >= 0 ? '+' : '';
  return `${sign}${value.toFixed(2)}%`;
}

function num(value: number | null, digits = 2): string {
  return value === null ? '—' : value.toLocaleString(undefined, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

/**
 * Perpetuals ranked by the absolute annualized funding of their newest sample.
 *
 * Funding is the perpetual swap's periodic payment between longs and shorts;
 * a high positive rate means longs pay (crowded longs), a deep negative one
 * means shorts pay. Ranking by the absolute rate puts the most lopsided
 * positioning first, which is where carry trades are worth a look.
 */
export default function FundingArbitragePanel() {
  const [rows, setRows] = useState<DerivativeSample[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const download = async (format: 'csv' | 'json') => {
    setError(null);
    try {
      const blob = await client.exportFundingArbitrage(50, format);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `funding-arbitrage.${format}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'export failed');
    }
  };

  useEffect(() => {
    let cancelled = false;
    client
      .getFundingArbitrage()
      .then((result) => {
        if (!cancelled) setRows(result);
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'failed to load funding');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900/60 p-4">
      <header className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-gray-200">Funding arbitrage</h2>
          <p className="text-xs text-gray-500">
            Perpetuals ranked by absolute annualized funding from the newest
            derivatives sample. Positive funding: longs pay shorts.
          </p>
        </div>
        <div className="flex gap-2">
          <button type="button" aria-label="Export funding arbitrage CSV" onClick={() => void download('csv')} className="rounded bg-gray-800 px-2 py-1 text-xs text-gray-300 hover:bg-gray-700">CSV</button>
          <button type="button" aria-label="Export funding arbitrage JSON" onClick={() => void download('json')} className="rounded bg-gray-800 px-2 py-1 text-xs text-gray-300 hover:bg-gray-700">JSON</button>
        </div>
      </header>
      {loading && <p className="text-xs text-gray-500">Loading funding…</p>}
      {error && (
        <p role="alert" className="text-xs text-red-400">
          {error}
        </p>
      )}
      {!loading && !error && rows.length === 0 && (
        <p className="text-xs text-gray-500">No derivatives samples yet.</p>
      )}
      {rows.length > 0 && (
        <table className="w-full text-left text-xs">
          <thead className="text-gray-500">
            <tr>
              <th className="py-1 pr-3 font-medium">Symbol</th>
              <th className="py-1 pr-3 font-medium">Funding (ann.)</th>
              <th className="py-1 pr-3 font-medium">Open interest</th>
              <th className="py-1 pr-3 font-medium">Long/short</th>
              <th className="py-1 font-medium">Mark</th>
            </tr>
          </thead>
          <tbody className="text-gray-300">
            {rows.map((row) => (
              <tr key={row.symbol} className="border-t border-gray-800">
                <td className="py-1 pr-3 font-medium text-gray-200">{row.symbol}</td>
                <td
                  className={`py-1 pr-3 ${
                    row.annualized_funding_pct >= 0 ? 'text-green-400' : 'text-red-400'
                  }`}
                >
                  {pct(row.annualized_funding_pct)}
                </td>
                <td className="py-1 pr-3">{num(row.open_interest, 0)}</td>
                <td className="py-1 pr-3">{num(row.long_short_ratio)}</td>
                <td className="py-1">{num(row.mark_price)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <FundingCarryPanel />
    </section>
  );
}
