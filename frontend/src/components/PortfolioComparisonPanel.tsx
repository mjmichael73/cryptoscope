import { useState } from 'react';
import { client } from '../api/client';
import type { PaperAnalytics, PaperPortfolio } from '../types';

interface Props {
  portfolios: PaperPortfolio[];
}

function pct(value: number): string {
  const sign = value >= 0 ? '+' : '';
  return `${sign}${value.toFixed(2)}%`;
}

function num(value: number | null, digits = 2): string {
  return value === null ? '—' : value.toFixed(digits);
}

/**
 * Compares several paper portfolios in one read and shows the ranking.
 *
 * Every selected id is read under the caller's tenant; an unknown or foreign
 * id fails the whole comparison instead of being silently skipped, so a row
 * here always means a portfolio the tenant owns.
 */
export default function PortfolioComparisonPanel({ portfolios }: Props) {
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [rows, setRows] = useState<PaperAnalytics[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = (id: string) => {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const compare = async () => {
    setLoading(true);
    setError(null);
    try {
      setRows(await client.comparePaperPortfolios([...selected].sort()));
    } catch (cause) {
      setRows([]);
      setError(cause instanceof Error ? cause.message : 'Could not compare portfolios');
    } finally {
      setLoading(false);
    }
  };

  const byId = new Map(portfolios.map((portfolio) => [portfolio.id, portfolio]));
  const enough = selected.size >= 2 && selected.size <= 10;

  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900/60 p-4">
      <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-gray-200">Compare portfolios</h3>
          <p className="text-xs text-gray-500">
            Rank 2–10 paper portfolios by total return in one read.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void compare()}
          disabled={!enough || loading}
          className="rounded bg-violet-600 px-3 py-1 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-50"
        >
          {loading ? 'Comparing…' : 'Compare'}
        </button>
      </header>
      <div className="mb-3 flex flex-wrap gap-3">
        {portfolios.map((portfolio) => (
          <label
            key={portfolio.id}
            className="flex items-center gap-1.5 text-xs text-gray-400"
          >
            <input
              type="checkbox"
              checked={selected.has(portfolio.id)}
              onChange={() => toggle(portfolio.id)}
              className="accent-violet-500"
            />
            {portfolio.symbol} {portfolio.interval}
          </label>
        ))}
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-400">
          {error}
        </p>
      )}
      {rows.length > 0 && (
        <table className="w-full text-left text-xs">
          <thead className="text-gray-500">
            <tr>
              <th className="py-1 pr-3 font-medium">#</th>
              <th className="py-1 pr-3 font-medium">Portfolio</th>
              <th className="py-1 pr-3 font-medium">Return</th>
              <th className="py-1 pr-3 font-medium">Max DD</th>
              <th className="py-1 pr-3 font-medium">Win rate</th>
              <th className="py-1 pr-3 font-medium">Trades</th>
              <th className="py-1 font-medium">Sharpe</th>
            </tr>
          </thead>
          <tbody className="text-gray-300">
            {rows.map((row, index) => {
              const portfolio = byId.get(row.portfolio_id);
              return (
                <tr key={row.portfolio_id} className="border-t border-gray-800">
                  <td className="py-1 pr-3 text-gray-500">{index + 1}</td>
                  <td className="py-1 pr-3 text-gray-200">
                    {portfolio
                      ? `${portfolio.symbol} ${portfolio.interval}`
                      : row.portfolio_id}
                  </td>
                  <td
                    className={`py-1 pr-3 ${
                      row.total_return_pct >= 0 ? 'text-green-400' : 'text-red-400'
                    }`}
                  >
                    {pct(row.total_return_pct)}
                  </td>
                  <td className="py-1 pr-3">{row.max_drawdown_pct.toFixed(2)}%</td>
                  <td className="py-1 pr-3">
                    {row.win_rate_pct === null ? '—' : `${row.win_rate_pct.toFixed(1)}%`}
                  </td>
                  <td className="py-1 pr-3">{row.closed_trades}</td>
                  <td className="py-1">{num(row.sharpe)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
