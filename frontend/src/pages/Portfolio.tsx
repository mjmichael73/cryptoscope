import { type FormEvent, useCallback, useEffect, useMemo, useState } from 'react';
import { client } from '../api/client';
import RebalancePanel from '../components/RebalancePanel';
import DriftPanel from '../components/DriftPanel';
import StressTestPanel from '../components/StressTestPanel';
import DcaPanel from '../components/DcaPanel';
import { buildEquitySeries, type CandlePoint } from '../lib/portfolioSeries';
import type {
  Portfolio,
  PortfolioDetail,
  PortfolioRisk,
  PortfolioSide,
  PortfolioSnapshot,
  PortfolioValuation,
} from '../types';

function money(value: number): string {
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function pct(value: number): string {
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`;
}

function tone(value: number): string {
  if (value > 0) return 'text-emerald-400';
  if (value < 0) return 'text-rose-400';
  return 'text-gray-400';
}

function Sparkline({ values }: { values: number[] }) {
  if (values.length < 2) {
    return <p className="text-sm text-gray-500">Not enough history yet for a sparkline.</p>;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * 100;
      const y = 30 - ((value - min) / span) * 28;
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(' ');
  const last = values[values.length - 1] >= values[0];
  return (
    <svg
      role="img"
      aria-label="Portfolio equity sparkline"
      viewBox="0 0 100 32"
      preserveAspectRatio="none"
      className="h-16 w-full"
    >
      <polyline
        fill="none"
        strokeWidth="1.5"
        points={points}
        className={last ? 'stroke-emerald-400' : 'stroke-rose-400'}
      />
    </svg>
  );
}

export default function PortfolioPage() {
  const [portfolios, setPortfolios] = useState<Portfolio[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<PortfolioDetail | null>(null);
  const [valuation, setValuation] = useState<PortfolioValuation | null>(null);
  const [risk, setRisk] = useState<PortfolioRisk | null>(null);
  const [history, setHistory] = useState<Record<string, CandlePoint[]>>({});
  const [snapshots, setSnapshots] = useState<PortfolioSnapshot[]>([]);
  const [savingSnapshot, setSavingSnapshot] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [name, setName] = useState('');
  const [creating, setCreating] = useState(false);

  const [symbol, setSymbol] = useState('');
  const [side, setSide] = useState<PortfolioSide>('long');
  const [quantity, setQuantity] = useState('');
  const [price, setPrice] = useState('');
  const [adding, setAdding] = useState(false);

  const [closingId, setClosingId] = useState<string | null>(null);
  const [closeQuantity, setCloseQuantity] = useState('');
  const [closePrice, setClosePrice] = useState('');
  const [savingId, setSavingId] = useState<string | null>(null);
  const [editQuantity, setEditQuantity] = useState<Record<string, string>>({});
  const [editCost, setEditCost] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await client.listPortfolios();
      setPortfolios(rows);
      setSelectedId((current) => current ?? rows[0]?.id ?? null);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load portfolios');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const loadDetail = useCallback(async (id: string) => {
    try {
      const portfolio = await client.getPortfolio(id);
      setDetail(portfolio);
      try {
        setSnapshots(await client.listPortfolioSnapshots(id));
      } catch {
        setSnapshots([]);
      }
      const open = portfolio.positions.filter(
        (position) => position.closed_at === null && position.quantity > 0,
      );
      setValuation(
        open.length
          ? await client.valuePortfolio(
              open.map((position) => ({
                symbol: position.symbol,
                side: position.side,
                quantity: position.quantity,
                average_cost: position.average_cost,
              })),
            )
          : null,
      );
      // The risk read is supplementary: a thin candle history must not take
      // the whole portfolio page down with it.
      setRisk(
        open.length
          ? await client
              .valuePortfolioRisk(
                open.map((position) => ({
                  symbol: position.symbol,
                  side: position.side,
                  quantity: position.quantity,
                  average_cost: position.average_cost,
                })),
                { benchmark: 'BTCUSDT', interval: '1h', lookback: 120 },
              )
              .catch(() => null)
          : null,
      );
      const symbols = [...new Set([...open.map((position) => position.symbol), 'BTCUSDT'])];
      const to = Date.now();
      const from = to - 7 * 24 * 60 * 60 * 1000;
      const results = await Promise.all(
        symbols.map(async (series) => {
          const response = await client.getCandles(series, '1h', from, to);
          return [
            series,
            response.candles.map((candle) => ({
              open_time_ms: candle.open_time_ms,
              close: candle.close,
            })),
          ] as const;
        }),
      );
      setHistory(Object.fromEntries(results));
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load the portfolio');
    }
  }, []);

  useEffect(() => {
    if (selectedId) void loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  const openPositions = useMemo(
    () =>
      (detail?.positions ?? []).filter(
        (position) => position.closed_at === null && position.quantity > 0,
      ),
    [detail],
  );

  const series = useMemo(
    () =>
      buildEquitySeries(
        openPositions.map((position) => ({
          symbol: position.symbol,
          quantity: position.quantity,
          side: position.side,
        })),
        history,
        'BTCUSDT',
      ),
    [openPositions, history],
  );

  const portfolioReturn =
    series.length > 1 && series[0].equity > 0
      ? (series[series.length - 1].equity / series[0].equity - 1) * 100
      : 0;
  const benchmarkReturn = series.length
    ? series[series.length - 1].benchmarkPct ?? 0
    : 0;

  const mark = (symbolName: string, sideName: PortfolioSide): number | null =>
    valuation?.positions.find(
      (position) => position.symbol === symbolName && position.side === sideName,
    )?.price ?? null;

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    setCreating(true);
    setError(null);
    setSuccess(null);
    try {
      const created = await client.createPortfolio(name.trim());
      setSuccess(`Portfolio "${name.trim()}" created`);
      setName('');
      await load();
      setSelectedId(created.id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Portfolio could not be created');
    } finally {
      setCreating(false);
    }
  };

  const saveSnapshot = async () => {
    if (!selectedId || !valuation) return;
    setSavingSnapshot(true);
    setError(null);
    try {
      await client.createPortfolioSnapshot(selectedId, {
        total_market_value: valuation.total_market_value,
        total_cost_basis: valuation.total_cost_basis,
        total_unrealized_pnl: valuation.total_unrealized_pnl,
        as_of_ms: valuation.as_of_ms,
      });
      setSnapshots(await client.listPortfolioSnapshots(selectedId));
      setSuccess('Valuation snapshot saved');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Snapshot could not be saved');
    } finally {
      setSavingSnapshot(false);
    }
  };

  const deleteSnapshot = async (snapshotId: string) => {
    if (!selectedId) return;
    if (!window.confirm('Delete this snapshot?')) return;
    setError(null);
    try {
      await client.deletePortfolioSnapshot(selectedId, snapshotId);
      setSnapshots((prev) => prev.filter((s) => s.id !== snapshotId));
      setSuccess('Snapshot deleted');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Snapshot could not be deleted');
    }
  };

  const clearSnapshots = async () => {
    if (!selectedId) return;
    if (!window.confirm('Clear all valuation snapshots for this portfolio? This cannot be undone.')) return;
    setError(null);
    try {
      await client.clearPortfolioSnapshots(selectedId);
      setSnapshots([]);
      setSuccess('Snapshot history cleared');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Snapshot history could not be cleared');
    }
  };

  const clearPositions = async () => {
    if (!selectedId) return;
    if (!window.confirm('Clear all positions from this portfolio? This cannot be undone.')) return;
    setError(null);
    setSuccess(null);
    try {
      await client.clearPortfolioPositions(selectedId);
      setDetail((prev) => (prev ? { ...prev, positions: [] } : prev));
      setValuation(null);
      setSuccess('Positions cleared');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Positions could not be cleared');
    }
  };

  const handleAdd = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedId) return;
    setAdding(true);
    setError(null);
    setSuccess(null);
    try {
      await client.addPortfolioPosition(selectedId, {
        symbol: symbol.trim(),
        side,
        quantity: Number(quantity),
        price: Number(price),
      });
      setSuccess(`Position ${symbol.trim().toUpperCase()} added`);
      setSymbol('');
      setQuantity('');
      setPrice('');
      await loadDetail(selectedId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Position could not be added');
    } finally {
      setAdding(false);
    }
  };

  const handleEdit = async (positionId: string, symbolName: string) => {
    if (!selectedId) return;
    const current = detail?.positions.find((position) => position.id === positionId);
    setSavingId(positionId);
    setError(null);
    setSuccess(null);
    try {
      await client.updatePortfolioPosition(selectedId, positionId, {
        quantity: Number(editQuantity[positionId] ?? current?.quantity ?? 0),
        average_cost: Number(editCost[positionId] ?? current?.average_cost ?? 0),
      });
      setSuccess(`Position ${symbolName} updated`);
      await loadDetail(selectedId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Position could not be updated');
    } finally {
      setSavingId(null);
    }
  };

  const handleClose = async (positionId: string, symbolName: string) => {
    if (!selectedId) return;
    setSavingId(positionId);
    setError(null);
    setSuccess(null);
    try {
      await client.closePortfolioPosition(selectedId, positionId, {
        quantity: Number(closeQuantity),
        price: Number(closePrice),
      });
      setSuccess(`Position ${symbolName} closed`);
      setClosingId(null);
      await loadDetail(selectedId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Position could not be closed');
    } finally {
      setSavingId(null);
    }
  };

  const handleDelete = async (portfolio: Portfolio) => {
    if (!window.confirm(`Delete "${portfolio.name}"?`)) return;
    setError(null);
    setSuccess(null);
    try {
      await client.deletePortfolio(portfolio.id);
      setSuccess(`Portfolio "${portfolio.name}" deleted`);
      setSelectedId(null);
      setDetail(null);
      setValuation(null);
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Portfolio could not be deleted');
    }
  };

  const handleRename = async (portfolio: Portfolio) => {
    const next = window.prompt('Rename portfolio', portfolio.name);
    if (next === null) return;
    const name = next.trim();
    if (!name || name === portfolio.name) return;
    setError(null);
    setSuccess(null);
    try {
      await client.renamePortfolio(portfolio.id, name);
      setSuccess(`Portfolio renamed to "${name}"`);
      await load();
      if (selectedId === portfolio.id) await loadDetail(portfolio.id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Portfolio could not be renamed');
    }
  };

  const handleDuplicate = async (portfolio: Portfolio) => {
    setError(null);
    setSuccess(null);
    try {
      const created = await client.duplicatePortfolio(portfolio.id);
      setSuccess(`Portfolio "${portfolio.name}" duplicated`);
      await load();
      setSelectedId(created.id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Portfolio could not be duplicated');
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header>
        <h2 className="text-xl font-bold text-gray-100">Portfolio</h2>
        <p className="mt-1 text-sm text-gray-400">
          Track your holdings and mark them to live market prices
        </p>
      </header>

      {error && (
        <p role="alert" className="rounded-lg border border-rose-900 bg-rose-950/40 px-4 py-3 text-sm text-rose-300">
          {error}
        </p>
      )}
      {success && (
        <p role="status" className="rounded-lg border border-emerald-900 bg-emerald-950/40 px-4 py-3 text-sm text-emerald-300">
          {success}
        </p>
      )}

      <form onSubmit={handleCreate} className="flex flex-wrap items-end gap-3 rounded-xl border border-gray-800 bg-gray-900 p-5">
        <div className="min-w-0 flex-1">
          <label htmlFor="portfolio-name" className="mb-1.5 block text-sm text-gray-300">New portfolio name</label>
          <input
            id="portfolio-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Spot book"
            className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400"
          />
        </div>
        <button type="submit" disabled={creating || !name.trim()} className="min-h-11 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50">
          {creating ? 'Creating…' : 'Create portfolio'}
        </button>
      </form>

      <section aria-label="Portfolios" className="rounded-xl border border-gray-800 bg-gray-900 p-5">
        <h3 className="text-sm font-semibold text-gray-200">Your portfolios</h3>
        {loading ? (
          <p className="mt-2 text-sm text-gray-400">Loading…</p>
        ) : portfolios.length === 0 ? (
          <p className="mt-2 text-sm text-gray-500">No portfolios yet. Create one above.</p>
        ) : (
          <ul className="mt-3 flex flex-wrap gap-2">
            {portfolios.map((portfolio) => (
              <li key={portfolio.id} className="flex items-center gap-1">
                <button
                  type="button"
                  aria-pressed={portfolio.id === selectedId}
                  onClick={() => setSelectedId(portfolio.id)}
                  className={`min-h-11 rounded-lg border px-3 text-sm ${portfolio.id === selectedId ? 'border-violet-500 bg-violet-950/60 text-violet-200' : 'border-gray-700 text-gray-300 hover:bg-gray-800'}`}
                >
                  {portfolio.name}
                </button>
                <button
                  type="button"
                  aria-label={`Rename ${portfolio.name}`}
                  onClick={() => void handleRename(portfolio)}
                  className="min-h-11 rounded-lg border border-gray-700 px-3 text-xs text-gray-300 hover:bg-gray-800"
                >
                  Rename
                </button>
                <button
                  type="button"
                  aria-label={`Duplicate ${portfolio.name}`}
                  onClick={() => void handleDuplicate(portfolio)}
                  className="min-h-11 rounded-lg border border-gray-700 px-3 text-xs text-gray-300 hover:bg-gray-800"
                >
                  Duplicate
                </button>
                <button
                  type="button"
                  aria-label={`Delete ${portfolio.name}`}
                  onClick={() => void handleDelete(portfolio)}
                  className="grid min-h-11 min-w-11 place-items-center rounded-lg border border-gray-700 text-gray-400 hover:bg-gray-800 hover:text-rose-300"
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      {detail && (
        <section aria-label="Portfolio detail" className="space-y-4 rounded-xl border border-gray-800 bg-gray-900 p-5">
          <div className="flex items-baseline justify-between">
            <h3 className="text-lg font-semibold text-gray-100">{detail.name}</h3>
            <p className="text-xs text-gray-500">marked at the latest candle close</p>
          </div>

          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg bg-gray-800/60 p-3">
              <dt className="text-xs uppercase tracking-wide text-gray-500">Market value</dt>
              <dd className="mt-1 text-lg font-semibold text-gray-100">{money(valuation?.total_market_value ?? 0)}</dd>
            </div>
            <div className="rounded-lg bg-gray-800/60 p-3">
              <dt className="text-xs uppercase tracking-wide text-gray-500">Cost basis</dt>
              <dd className="mt-1 text-lg font-semibold text-gray-100">{money(valuation?.total_cost_basis ?? 0)}</dd>
            </div>
            <div className="rounded-lg bg-gray-800/60 p-3">
              <dt className="text-xs uppercase tracking-wide text-gray-500">Unrealized PnL</dt>
              <dd className={`mt-1 text-lg font-semibold ${tone(valuation?.total_unrealized_pnl ?? 0)}`}>
                {money(valuation?.total_unrealized_pnl ?? 0)}
              </dd>
            </div>
            <div className="rounded-lg bg-gray-800/60 p-3">
              <dt className="text-xs uppercase tracking-wide text-gray-500">7d vs BTC</dt>
              <dd className={`mt-1 text-lg font-semibold ${tone(portfolioReturn - benchmarkReturn)}`}>
                {pct(portfolioReturn - benchmarkReturn)}
              </dd>
            </div>
          </dl>

          {risk && (
            <dl
              aria-label="Portfolio risk"
              className="grid grid-cols-2 gap-3 sm:grid-cols-4"
            >
              {[
                { label: 'Top holding', value: `${risk.top_holding_pct.toFixed(1)}%` },
                { label: 'HHI', value: risk.hhi.toFixed(3) },
                {
                  label: 'VaR 95%',
                  value: `${risk.var_95_pct.toFixed(2)}% (${money(risk.var_95)})`,
                },
                {
                  label: `Beta vs ${risk.benchmark}`,
                  value: risk.beta === null ? '—' : risk.beta.toFixed(2),
                },
              ].map((stat) => (
                <div key={stat.label} className="rounded-lg bg-gray-800/60 p-3">
                  <dt className="text-xs uppercase tracking-wide text-gray-500">
                    {stat.label}
                  </dt>
                  <dd className="mt-1 font-mono text-sm text-gray-100">{stat.value}</dd>
                </div>
              ))}
            </dl>
          )}

          <div className="rounded-lg bg-gray-800/40 p-3">
            <p className="mb-1 text-xs uppercase tracking-wide text-gray-500">
              Equity (7d) · portfolio {pct(portfolioReturn)} · BTC {pct(benchmarkReturn)}
            </p>
            <Sparkline values={series.map((point) => point.equity)} />
          </div>

          {valuation && valuation.positions.length > 0 && (
            <>
              <RebalancePanel
                positions={valuation.positions
                  .filter((p) => p.price > 0)
                  .map((p) => ({ symbol: p.symbol, side: p.side, quantity: p.quantity, price: p.price }))}
              />
              <DriftPanel
                positions={valuation.positions
                  .filter((p) => p.price > 0)
                  .map((p) => ({ symbol: p.symbol, side: p.side, quantity: p.quantity, price: p.price }))}
              />
              <StressTestPanel
                positions={valuation.positions
                  .filter((p) => p.price > 0)
                  .map((p) => ({ symbol: p.symbol, side: p.side, quantity: p.quantity, price: p.price }))}
              />
            </>
          )}

          {valuation && valuation.missing_symbols.length > 0 && (
            <p role="status" className="text-sm text-amber-300">
              No prices yet for {valuation.missing_symbols.join(', ')}
            </p>
          )}

          <section className="space-y-3 rounded-lg border border-gray-800 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="text-sm font-semibold text-gray-200">Valuation history</h4>
                <p className="text-xs text-gray-500">Save point-in-time portfolio values and track them over time.</p>
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => void saveSnapshot()}
                  disabled={!valuation || savingSnapshot}
                  className="min-h-9 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50"
                >
                  {savingSnapshot ? 'Saving…' : 'Save snapshot'}
                </button>
                {(['csv','json'] as const).map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    disabled={!selectedId || snapshots.length === 0}
                    onClick={async () => {
                      if (!selectedId) return;
                      try {
                        const blob = await client.exportPortfolioSnapshots(selectedId, fmt);
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url; a.download = `portfolio-snapshots-${selectedId}.${fmt}`; a.click();
                        URL.revokeObjectURL(url);
                      } catch (err) { setError(err instanceof Error ? err.message : 'Export failed'); }
                    }}
                    className="min-h-9 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50"
                  >Export {fmt.toUpperCase()}</button>
                ))}
                <button
                  type="button"
                  disabled={!selectedId || snapshots.length === 0}
                  onClick={() => void clearSnapshots()}
                  className="min-h-9 rounded-lg border border-red-900/60 px-3 text-xs font-medium text-red-200 hover:bg-red-950/40 disabled:opacity-50"
                >Clear history</button>
              </div>
            </div>
            {snapshots.length > 0 ? (
              <>
                <Sparkline values={[...snapshots].reverse().map((s) => s.total_market_value)} />
                <div className="overflow-x-auto">
                  <table aria-label="Portfolio valuation history" className="w-full text-left text-xs">
                    <thead className="text-gray-500">
                      <tr>
                        <th className="py-1 pr-3 font-medium">Time</th>
                        <th className="py-1 pr-3 font-medium">Market value</th>
                        <th className="py-1 pr-3 font-medium">Cost basis</th>
                        <th className="py-1 pr-3 font-medium">Unrealized</th>
                        <th className="py-1 font-medium">Action</th>
                      </tr>
                    </thead>
                    <tbody className="text-gray-300">
                      {snapshots.slice(0, 10).map((snapshot) => (
                        <tr key={snapshot.id} className="border-t border-gray-800">
                          <td className="py-1 pr-3 text-gray-400">{new Date(snapshot.as_of_ms).toLocaleString()}</td>
                          <td className="py-1 pr-3">{money(snapshot.total_market_value)}</td>
                          <td className="py-1 pr-3">{money(snapshot.total_cost_basis)}</td>
                          <td className={`py-1 pr-3 ${tone(snapshot.total_unrealized_pnl)}`}>{money(snapshot.total_unrealized_pnl)}</td>
                          <td className="py-1">
                            <button
                              type="button"
                              onClick={() => void deleteSnapshot(snapshot.id)}
                              className="rounded border border-rose-900/60 px-2 py-0.5 text-[11px] text-rose-300 hover:bg-rose-950/40"
                            >
                              Delete
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : (
              <p className="text-sm text-gray-500">No snapshots yet. Save one to start tracking value over time.</p>
            )}
          </section>

          <form onSubmit={handleAdd} className="space-y-3 rounded-lg border border-gray-800 p-4">
            <h4 className="text-sm font-semibold text-gray-200">Add a position</h4>
            <div className="grid gap-3 sm:grid-cols-4">
              <div>
                <label htmlFor="position-symbol" className="mb-1 block text-xs text-gray-400">Symbol</label>
                <input id="position-symbol" value={symbol} onChange={(event) => setSymbol(event.target.value)} placeholder="BTCUSDT" className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 font-mono text-sm text-gray-100" />
              </div>
              <div>
                <label htmlFor="position-side" className="mb-1 block text-xs text-gray-400">Side</label>
                <select id="position-side" value={side} onChange={(event) => setSide(event.target.value as PortfolioSide)} className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100">
                  <option value="long">long</option>
                  <option value="short">short</option>
                </select>
              </div>
              <div>
                <label htmlFor="position-quantity" className="mb-1 block text-xs text-gray-400">Quantity</label>
                <input id="position-quantity" value={quantity} onChange={(event) => setQuantity(event.target.value)} inputMode="decimal" className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100" />
              </div>
              <div>
                <label htmlFor="position-price" className="mb-1 block text-xs text-gray-400">Entry price</label>
                <input id="position-price" value={price} onChange={(event) => setPrice(event.target.value)} inputMode="decimal" className="min-h-11 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 text-sm text-gray-100" />
              </div>
            </div>
            <button type="submit" disabled={adding || !symbol.trim() || !quantity || !price} className="min-h-11 rounded-lg bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-500 disabled:opacity-50">
              {adding ? 'Adding…' : 'Add position'}
            </button>
          </form>

          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-sm font-semibold text-gray-200">Open positions</h4>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={!selectedId}
                  onClick={async () => {
                    if (!selectedId) return;
                    const raw = window.prompt('Paste positions JSON array: [{"symbol":"BTCUSDT","side":"long","quantity":1,"average_cost":50000}]');
                    if (!raw) return;
                    try {
                      const positions = JSON.parse(raw);
                      const res = await client.importPortfolioPositions(selectedId, positions);
                      setSuccess(`Imported positions (${res.created} created, ${res.updated} updated)`);
                      await load();
                      await loadDetail(selectedId);
                    } catch (err) {
                      setError(err instanceof Error ? err.message : 'Could not import positions');
                    }
                  }}
                  className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-gray-800 disabled:opacity-50"
                >
                  Import positions
                </button>
                {(['csv','json'] as const).map((fmt) => (
                  <button
                    key={`p-${fmt}`}
                    type="button"
                    disabled={!selectedId}
                    onClick={async () => {
                      if (!selectedId) return;
                      try {
                        const blob = await client.exportPortfolio(selectedId, fmt);
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url; a.download = `portfolio-${selectedId}.${fmt}`; a.click();
                        URL.revokeObjectURL(url);
                      } catch (err) { setError(err instanceof Error ? err.message : 'Export failed'); }
                    }}
                    className="min-h-9 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50"
                  >Portfolio {fmt.toUpperCase()}</button>
                ))}
                {(['csv','json'] as const).map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    disabled={!selectedId}
                    onClick={async () => {
                      if (!selectedId) return;
                      try {
                        const blob = await client.exportPortfolioPositions(selectedId, fmt);
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement('a');
                        a.href = url; a.download = `portfolio-positions-${selectedId}.${fmt}`; a.click();
                        URL.revokeObjectURL(url);
                      } catch (err) { setError(err instanceof Error ? err.message : 'Export failed'); }
                    }}
                    className="min-h-9 rounded-lg border border-gray-700 px-3 text-xs font-medium text-gray-200 hover:bg-gray-800 disabled:opacity-50"
                  >Positions {fmt.toUpperCase()}</button>
                ))}
                <button
                  type="button"
                  disabled={!selectedId}
                  onClick={() => void clearPositions()}
                  className="min-h-9 rounded-lg border border-red-800/60 px-3 text-xs font-medium text-red-300 hover:bg-gray-800 disabled:opacity-50"
                >
                  Clear positions
                </button>
              </div>
            </div>
            {openPositions.length === 0 ? (
              <p className="text-sm text-gray-500">No open positions.</p>
            ) : (
              openPositions.map((position) => {
                const markPrice = mark(position.symbol, position.side);
                const valued = valuation?.positions.find(
                  (row) => row.symbol === position.symbol && row.side === position.side,
                );
                return (
                  <article key={position.id} aria-label={`Position ${position.symbol} ${position.side}`} className="rounded-lg border border-gray-800 p-4">
                    <header className="flex flex-wrap items-baseline justify-between gap-2">
                      <p className="font-mono text-sm font-semibold text-gray-100">
                        {position.symbol} <span className="ml-1 rounded bg-gray-800 px-1.5 py-0.5 text-xs text-gray-300">{position.side}</span>
                      </p>
                      <p className="text-xs text-gray-400">
                        {position.quantity} @ {money(position.average_cost)}
                      </p>
                    </header>
                    <dl className="mt-2 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
                      <div><dt className="text-xs text-gray-500">Mark</dt><dd className="text-gray-200">{markPrice === null ? '—' : money(markPrice)}</dd></div>
                      <div><dt className="text-xs text-gray-500">Market value</dt><dd className="text-gray-200">{money(valued?.market_value ?? 0)}</dd></div>
                      <div><dt className="text-xs text-gray-500">Unrealized</dt><dd className={tone(valued?.unrealized_pnl ?? 0)}>{money(valued?.unrealized_pnl ?? 0)}</dd></div>
                      <div><dt className="text-xs text-gray-500">Allocation</dt><dd className="text-gray-200">{(valued?.allocation_pct ?? 0).toFixed(1)}%</dd></div>
                    </dl>
                    <p className="mt-1 text-xs text-gray-500">Realized: {money(position.realized_pnl)}</p>

                    <form
                      onSubmit={(event) => {
                        event.preventDefault();
                        void handleEdit(position.id, position.symbol);
                      }}
                      className="mt-3 flex flex-wrap items-end gap-2"
                    >
                      <div>
                        <label htmlFor={`edit-quantity-${position.id}`} className="mb-1 block text-xs text-gray-400">Edit quantity</label>
                        <input id={`edit-quantity-${position.id}`} defaultValue={position.quantity} onChange={(event) => setEditQuantity((current) => ({ ...current, [position.id]: event.target.value }))} className="min-h-9 w-24 rounded-lg border border-gray-700 bg-gray-800 px-2 text-sm text-gray-100" />
                      </div>
                      <div>
                        <label htmlFor={`edit-cost-${position.id}`} className="mb-1 block text-xs text-gray-400">Edit average cost</label>
                        <input id={`edit-cost-${position.id}`} defaultValue={position.average_cost} onChange={(event) => setEditCost((current) => ({ ...current, [position.id]: event.target.value }))} className="min-h-9 w-24 rounded-lg border border-gray-700 bg-gray-800 px-2 text-sm text-gray-100" />
                      </div>
                      <button type="submit" disabled={savingId === position.id} className="min-h-9 rounded-lg border border-gray-700 px-3 text-sm text-gray-200 hover:bg-gray-800 disabled:opacity-50">
                        Save {position.symbol}
                      </button>
                    </form>

                    {closingId === position.id ? (
                      <div className="mt-3 flex flex-wrap items-end gap-2">
                        <div>
                          <label htmlFor={`close-quantity-${position.id}`} className="mb-1 block text-xs text-gray-400">Close quantity</label>
                          <input id={`close-quantity-${position.id}`} value={closeQuantity} onChange={(event) => setCloseQuantity(event.target.value)} className="min-h-9 w-24 rounded-lg border border-gray-700 bg-gray-800 px-2 text-sm text-gray-100" />
                        </div>
                        <div>
                          <label htmlFor={`close-price-${position.id}`} className="mb-1 block text-xs text-gray-400">Close price</label>
                          <input id={`close-price-${position.id}`} value={closePrice} onChange={(event) => setClosePrice(event.target.value)} className="min-h-9 w-24 rounded-lg border border-gray-700 bg-gray-800 px-2 text-sm text-gray-100" />
                        </div>
                        <button type="button" disabled={savingId === position.id} onClick={() => void handleClose(position.id, position.symbol)} className="min-h-9 rounded-lg bg-rose-600 px-3 text-sm font-medium text-white hover:bg-rose-500 disabled:opacity-50">
                          Confirm close
                        </button>
                        <button type="button" onClick={() => setClosingId(null)} className="min-h-9 rounded-lg border border-gray-700 px-3 text-sm text-gray-300 hover:bg-gray-800">
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => {
                          setClosingId(position.id);
                          setCloseQuantity(String(position.quantity));
                          setClosePrice(markPrice === null ? '' : String(markPrice));
                        }}
                        className="mt-3 min-h-9 rounded-lg border border-rose-900 px-3 text-sm text-rose-300 hover:bg-rose-950/40"
                      >
                        Close {position.symbol}
                      </button>
                    )}
                  </article>
                );
              })
            )}
          </div>
        </section>
      )}

      <DcaPanel />
    </div>
  );
}
