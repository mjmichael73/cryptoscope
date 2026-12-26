import { useCallback, useEffect, useState } from "react";
import { client } from "../api/client";
import PortfolioComparisonPanel from "../components/PortfolioComparisonPanel";
import PositionSizingPanel from "../components/PositionSizingPanel";
import StrategyOptimizerPanel from "../components/StrategyOptimizerPanel";
import ExecutionQualityPanel from "../components/ExecutionQualityPanel";
import type {
  Comparator,
  PaperAnalytics,
  PaperEquityPoint,
  PaperPortfolio,
  RuleCondition,
  Strategy,
  StrategyBacktest,
  StrategyComparison,
} from "../types";

const INTERVALS = ["1m", "5m", "1h"];
const ENTRY_COMPARATORS: Comparator[] = ["above", "crosses_above", "rsi_above"];
const EXIT_COMPARATORS: Comparator[] = ["below", "crosses_below", "rsi_below"];
const BACKTEST_DAYS = 7;
/** How many equity points the mini curve draws. */
export const EQUITY_POINTS = 60;

function condition(
  symbol: string,
  comparator: Comparator,
  threshold: number,
): RuleCondition {
  return { type: "condition", symbol, comparator, threshold };
}

function equityPoints(result: StrategyBacktest): number[] {
  const curve = result.equity_curve.slice(-EQUITY_POINTS);
  if (curve.length === 0) return [];
  const min = Math.min(...curve.map((point) => point.equity));
  const max = Math.max(...curve.map((point) => point.equity));
  const span = max - min || 1;
  return curve.map((point) => ((point.equity - min) / span) * 100);
}

/** A tiny realized-equity curve for one paper portfolio, with an optional
 * buy-and-hold benchmark drawn dashed on the same scale. */
function EquitySparkline({
  points,
  benchmark = [],
}: {
  points: PaperEquityPoint[];
  benchmark?: PaperEquityPoint[];
}) {
  const values = [...points, ...benchmark].map((point) => point.equity);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const path = (series: PaperEquityPoint[]) =>
    series
      .map((point, index) => {
        const x = series.length > 1 ? (index / (series.length - 1)) * 100 : 0;
        const y = 28 - ((point.equity - min) / span) * 26;
        return `${x.toFixed(2)},${y.toFixed(2)}`;
      })
      .join(" ");
  return (
    <svg
      aria-label="Equity curve"
      viewBox="0 0 100 30"
      preserveAspectRatio="none"
      className="mt-2 h-8 w-full"
    >
      {benchmark.length > 1 && (
        <polyline
          points={path(benchmark)}
          fill="none"
          stroke="currentColor"
          strokeWidth="1"
          strokeDasharray="2 2"
          className="text-gray-500"
        />
      )}
      <polyline
        points={path(points)}
        fill="none"
        stroke="currentColor"
        strokeWidth="1"
        className="text-violet-400"
      />
    </svg>
  );
}

/**
 * Strategy Lab: save entry/exit rule pairs, then replay them over history.
 * Definitions persist through command-service; the backtest runs in
 * alert-service against stored candles, so the browser only displays results.
 */
export default function StrategyLab() {
  const [symbols, setSymbols] = useState<string[]>([]);
  const [strategies, setStrategies] = useState<Strategy[]>([]);
  const [name, setName] = useState("");
  const [symbol, setSymbol] = useState("");
  const [interval_, setInterval_] = useState("1m");
  const [entryComparator, setEntryComparator] = useState<Comparator>("above");
  const [entryThreshold, setEntryThreshold] = useState(0);
  const [exitComparator, setExitComparator] = useState<Comparator>("below");
  const [exitThreshold, setExitThreshold] = useState(0);
  const [positionSize, setPositionSize] = useState(1);
  const [results, setResults] = useState<Record<string, StrategyBacktest>>({});
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");
  const [portfolios, setPortfolios] = useState<PaperPortfolio[]>([]);
  const [paperDetails, setPaperDetails] = useState<Record<string, PaperPortfolio>>({});
  const [paperAnalytics, setPaperAnalytics] = useState<Record<string, PaperAnalytics>>({});
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareDays, setCompareDays] = useState(7);
  const [comparison, setComparison] = useState<StrategyComparison | null>(null);
  const [comparing, setComparing] = useState(false);
  const [paperBusy, setPaperBusy] = useState("");
  // Optional protective exits applied when a paper portfolio starts, in
  // percent of the entry price.
  const [stopLoss, setStopLoss] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [trailingStop, setTrailingStop] = useState("");
  const [feeBps, setFeeBps] = useState("");
  const [slippageBps, setSlippageBps] = useState("");
  // Which strategy's inline optimizer panel is open.
  const [optimizingId, setOptimizingId] = useState("");

  const refresh = useCallback(async () => {
    try {
      setStrategies(await client.listStrategies());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load strategies");
    }
  }, []);

  const refreshPaper = useCallback(async () => {
    try {
      setPortfolios(await client.listPaperPortfolios());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load paper portfolios");
    }
  }, []);

  useEffect(() => {
    client
      .listSymbols()
      .then(({ symbols }) => {
        setSymbols(symbols);
        setSymbol((current) => current || symbols[0] || "");
      })
      .catch(() => setError("Could not load symbols"));
    void refresh();
    void refreshPaper();
  }, [refresh, refreshPaper]);

  const create = async () => {
    setError("");
    if (!name.trim() || !symbol) {
      setError("name and symbol are required");
      return;
    }
    try {
      await client.createStrategy({
        name: name.trim(),
        symbol,
        interval: interval_,
        entry_expression: condition(symbol, entryComparator, entryThreshold),
        exit_expression: condition(symbol, exitComparator, exitThreshold),
        position_size: positionSize,
      });
      setName("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the strategy");
    }
  };

  const runBacktest = async (strategy: Strategy) => {
    setBusyId(strategy.id);
    setError("");
    try {
      const result = await client.runStrategyBacktest({
        symbol: strategy.symbol,
        interval: strategy.interval,
        days: BACKTEST_DAYS,
        entry_expression: strategy.entry_expression,
        exit_expression: strategy.exit_expression,
        position_size: strategy.position_size,
      });
      setResults((previous) => ({ ...previous, [strategy.id]: result }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backtest failed");
    } finally {
      setBusyId("");
    }
  };

  const startPaper = async (strategy: Strategy) => {
    setPaperBusy(strategy.id);
    setError("");
    try {
      const pct = (value: string) => {
        const parsed = Number(value);
        return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
      };
      const bps = (value: string) => {
        const parsed = Number(value);
        return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
      };
      await client.createPaperPortfolio(strategy.id, 10_000, {
        stopLossPct: pct(stopLoss),
        takeProfitPct: pct(takeProfit),
        trailingStopPct: pct(trailingStop),
        feeBps: bps(feeBps),
        slippageBps: bps(slippageBps),
      });
      await refreshPaper();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start paper trading");
    } finally {
      setPaperBusy("");
    }
  };

  const stopPaper = async (id: string) => {
    setPaperBusy(id);
    setError("");
    try {
      await client.stopPaperPortfolio(id);
      await refreshPaper();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not stop paper trading");
    } finally {
      setPaperBusy("");
    }
  };

  const resetPaper = async (portfolio: PaperPortfolio) => {
    if (!window.confirm(`Reset "${portfolio.name ?? portfolio.symbol}"? This clears fills and the open position but keeps its configuration.`)) return;
    setPaperBusy(portfolio.id);
    setError("");
    try {
      await client.resetPaperPortfolio(portfolio.id);
      await refreshPaper();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reset paper portfolio");
    } finally {
      setPaperBusy("");
    }
  };

  const duplicatePaper = async (portfolio: PaperPortfolio) => {
    setPaperBusy(portfolio.id);
    setError("");
    try {
      await client.duplicatePaperPortfolio(portfolio.id);
      await refreshPaper();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not duplicate paper portfolio");
    } finally {
      setPaperBusy("");
    }
  };

  const deletePaper = async (portfolio: PaperPortfolio) => {
    if (!window.confirm(`Delete "${portfolio.name ?? portfolio.symbol}"? This removes the portfolio and its fills/positions.`)) return;
    setPaperBusy(portfolio.id);
    setError("");
    try {
      await client.deletePaperPortfolio(portfolio.id);
      setPaperDetails((current) => {
        const next = { ...current };
        delete next[portfolio.id];
        return next;
      });
      setPaperAnalytics((current) => {
        const next = { ...current };
        delete next[portfolio.id];
        return next;
      });
      await refreshPaper();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete paper portfolio");
    } finally {
      setPaperBusy("");
    }
  };

  const renamePaper = async (portfolio: PaperPortfolio) => {
    const next = window.prompt("Rename paper portfolio", portfolio.name ?? `${portfolio.symbol} ${portfolio.interval}`);
    if (next === null) return;
    const trimmed = next.trim();
    if (!trimmed) {
      setError("name must not be empty");
      return;
    }
    setPaperBusy(portfolio.id);
    setError("");
    try {
      await client.renamePaperPortfolio(portfolio.id, trimmed);
      await refreshPaper();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rename paper portfolio");
    } finally {
      setPaperBusy("");
    }
  };

  const loadPaperDetail = async (id: string) => {
    setPaperBusy(id);
    setError("");
    try {
      const detail = await client.getPaperPortfolio(id);
      setPaperDetails((previous) => ({ ...previous, [id]: detail }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the portfolio");
    } finally {
      setPaperBusy("");
    }
  };

  const loadPaperAnalytics = async (id: string) => {
    setPaperBusy(id);
    setError("");
    try {
      const analytics = await client.getPaperAnalytics(id);
      setPaperAnalytics((previous) => ({ ...previous, [id]: analytics }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load paper analytics");
    } finally {
      setPaperBusy("");
    }
  };

  const toggleCompare = (id: string) => {
    setCompareIds((current) =>
      current.includes(id) ? current.filter((x) => x !== id) : [...current, id],
    );
  };

  const runComparison = async () => {
    if (compareIds.length < 2) return;
    setComparing(true);
    setError("");
    try {
      setComparison(await client.compareStrategies(compareIds, compareDays));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not compare strategies");
    } finally {
      setComparing(false);
    }
  };

  const remove = async (id: string) => {
    setError("");
    try {
      await client.deleteStrategy(id);
      setResults((previous) => {
        const next = { ...previous };
        delete next[id];
        return next;
      });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the strategy");
    }
  };

  return (
    <div className="space-y-6 max-w-6xl">
      <div>
        <h2 className="text-xl font-bold">Strategy Lab</h2>
        <p className="text-sm text-gray-500 mt-1">
          Save entry/exit rules and replay them over history
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-red-800 bg-red-900/20 p-3 text-sm text-red-400">
          {error}
        </div>
      )}

      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <h3 className="mb-3 text-sm font-medium text-gray-300">New strategy</h3>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-xs text-gray-400">
            Name
            <input
              className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Breakout"
            />
          </label>
          <label className="text-xs text-gray-400">
            Symbol
            <select
              className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
            >
              {symbols.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <div className="text-xs text-gray-400">
            Interval
            <div className="mt-1 flex gap-1">
              {INTERVALS.map((iv) => (
                <button
                  key={iv}
                  type="button"
                  onClick={() => setInterval_(iv)}
                  className={`rounded px-3 py-1.5 text-xs font-medium ${
                    interval_ === iv
                      ? "bg-violet-600 text-white"
                      : "bg-gray-800 text-gray-400 hover:bg-gray-700"
                  }`}
                >
                  {iv}
                </button>
              ))}
            </div>
          </div>
          <label className="text-xs text-gray-400">
            Position size (0-1)
            <input
              type="number"
              min={0.05}
              max={1}
              step={0.05}
              className="mt-1 w-full rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
              value={positionSize}
              onChange={(e) => setPositionSize(Number(e.target.value))}
            />
          </label>
          <div className="text-xs text-gray-400">
            Entry
            <div className="mt-1 flex gap-1">
              <select
                aria-label="Entry comparator"
                className="rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-xs"
                value={entryComparator}
                onChange={(e) => setEntryComparator(e.target.value as Comparator)}
              >
                {ENTRY_COMPARATORS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <input
                aria-label="Entry threshold"
                type="number"
                className="w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-xs"
                value={entryThreshold}
                onChange={(e) => setEntryThreshold(Number(e.target.value))}
              />
            </div>
          </div>
          <div className="text-xs text-gray-400">
            Exit
            <div className="mt-1 flex gap-1">
              <select
                aria-label="Exit comparator"
                className="rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-xs"
                value={exitComparator}
                onChange={(e) => setExitComparator(e.target.value as Comparator)}
              >
                {EXIT_COMPARATORS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <input
                aria-label="Exit threshold"
                type="number"
                className="w-full rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-xs"
                value={exitThreshold}
                onChange={(e) => setExitThreshold(Number(e.target.value))}
              />
            </div>
          </div>
          <div className="flex items-end">
            <button
              type="button"
              onClick={() => void create()}
              className="rounded bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-500"
            >
              Save strategy
            </button>
          </div>
        </div>
      </div>

      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-medium text-gray-200">Compare strategies</h3>
            <p className="text-xs text-gray-500">
              Mark strategies with Compare, then rank them over the same window
              (each runs in its own market).
            </p>
          </div>
          <div className="flex items-end gap-2">
            <label className="text-xs text-gray-400">
              Days
              <input
                aria-label="Comparison days"
                type="number"
                min={1}
                max={90}
                className="mt-1 w-20 rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-xs"
                value={compareDays}
                onChange={(e) => setCompareDays(Number(e.target.value))}
              />
            </label>
            <button
              type="button"
              onClick={() => void runComparison()}
              disabled={compareIds.length < 2 || comparing}
              className="rounded bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-50"
            >
              {comparing ? "Comparing…" : `Compare selected (${compareIds.length})`}
            </button>
          </div>
        </div>
        {comparison && (
          <table className="mt-3 w-full text-xs">
            <thead>
              <tr className="text-left text-gray-500">
                <th className="py-1">#</th>
                <th className="py-1">Strategy</th>
                <th className="py-1">Return</th>
                <th className="py-1">Max DD</th>
                <th className="py-1">Sharpe</th>
                <th className="py-1">Trades</th>
                <th className="py-1">Win rate</th>
              </tr>
            </thead>
            <tbody>
              {comparison.rows.map((row, index) => (
                <tr key={row.strategy_id} className="border-t border-gray-800">
                  <td className="py-1 text-gray-500">{index + 1}</td>
                  <td className="py-1 text-gray-200">
                    {row.name}{" "}
                    <span className="text-gray-500">
                      {row.symbol} · {row.interval}
                    </span>
                  </td>
                  <td
                    className={`py-1 font-mono ${
                      row.total_return_pct >= 0 ? "text-emerald-400" : "text-red-400"
                    }`}
                  >
                    {row.total_return_pct >= 0 ? "+" : ""}
                    {row.total_return_pct.toFixed(2)}%
                  </td>
                  <td className="py-1 font-mono text-gray-400">
                    {row.max_drawdown_pct.toFixed(2)}%
                  </td>
                  <td className="py-1 font-mono text-gray-400">
                    {row.sharpe === null ? "—" : row.sharpe.toFixed(2)}
                  </td>
                  <td className="py-1 text-gray-400">{row.trades}</td>
                  <td className="py-1 text-gray-400">
                    {row.win_rate_pct === null ? "—" : `${row.win_rate_pct.toFixed(1)}%`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="space-y-3">
        {strategies.length === 0 && (
          <p className="text-sm text-gray-500">No strategies saved yet.</p>
        )}
        {strategies.map((strategy) => {
          const result = results[strategy.id];
          const points = result ? equityPoints(result) : [];
          return (
            <div
              key={strategy.id}
              className="rounded-lg border border-gray-800 bg-gray-900 p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-medium text-gray-200">{strategy.name}</h3>
                  <p className="text-xs text-gray-500">
                    {strategy.symbol} · {strategy.interval} · position{" "}
                    {(strategy.position_size * 100).toFixed(0)}%
                  </p>
                </div>
                <div className="flex gap-1">
                  <button
                    type="button"
                    onClick={() => void runBacktest(strategy)}
                    disabled={busyId === strategy.id}
                    className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 hover:bg-gray-700 disabled:opacity-50"
                  >
                    {busyId === strategy.id ? "Running…" : "Run backtest"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void startPaper(strategy)}
                    disabled={paperBusy === strategy.id}
                    className="rounded bg-emerald-900/50 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-800/60 disabled:opacity-50"
                  >
                    {paperBusy === strategy.id ? "Starting…" : "Paper trade"}
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setOptimizingId((current) =>
                        current === strategy.id ? "" : strategy.id,
                      )
                    }
                    className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-violet-300 hover:bg-gray-700"
                  >
                    Optimize
                  </button>
                  <button
                    type="button"
                    onClick={() => toggleCompare(strategy.id)}
                    className={`rounded px-3 py-1.5 text-xs font-medium ${
                      compareIds.includes(strategy.id)
                        ? "bg-violet-900/60 text-violet-200"
                        : "bg-gray-800 text-violet-300 hover:bg-gray-700"
                    }`}
                  >
                    {compareIds.includes(strategy.id) ? "Selected" : "Compare"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void remove(strategy.id)}
                    className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-red-400 hover:bg-gray-700"
                  >
                    Delete
                  </button>
                </div>
              </div>

              {optimizingId === strategy.id && (
                <StrategyOptimizerPanel strategy={strategy} />
              )}

              {result && (
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <div className="flex flex-wrap gap-4 text-xs">
                    <span className="text-gray-400">
                      Return{" "}
                      <span
                        className={
                          result.total_return_pct >= 0 ? "text-emerald-400" : "text-red-400"
                        }
                      >
                        {result.total_return_pct.toFixed(2)}%
                      </span>
                    </span>
                    <span className="text-gray-400">
                      Final equity{" "}
                      <span className="font-mono text-gray-300">
                        {result.final_equity.toFixed(2)}
                      </span>
                    </span>
                    <span className="text-gray-400">
                      Win rate{" "}
                      <span className="font-mono text-gray-300">
                        {result.win_rate_pct === null
                          ? "n/a"
                          : `${result.win_rate_pct.toFixed(1)}%`}
                      </span>
                    </span>
                    <span className="text-gray-400">
                      Max drawdown{" "}
                      <span className="font-mono text-red-400">
                        {result.max_drawdown_pct.toFixed(2)}%
                      </span>
                    </span>
                    <span className="text-gray-400">
                      Trades <span className="font-mono text-gray-300">{result.trades.length}</span>
                    </span>
                  </div>
                  {points.length > 0 && (
                    <div className="flex h-12 items-end gap-px" aria-label="Equity curve">
                      {points.map((height, index) => (
                        <div
                          key={index}
                          className="flex-1 rounded-t bg-violet-700"
                          style={{ height: `${Math.max(4, height)}%` }}
                        />
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-medium text-gray-300">Paper trading</h3>
          <span className="text-xs text-gray-500">
            Virtual portfolios follow live candles; no real orders are placed.
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
          <span className="text-gray-500">Protective exits (%, optional):</span>
          <label className="flex items-center gap-1">
            Stop
            <input
              aria-label="Stop loss percent"
              className="w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
              type="number"
              min={0}
              max={100}
              value={stopLoss}
              onChange={(event) => setStopLoss(event.target.value)}
            />
          </label>
          <label className="flex items-center gap-1">
            Target
            <input
              aria-label="Take profit percent"
              className="w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
              type="number"
              min={0}
              max={100}
              value={takeProfit}
              onChange={(event) => setTakeProfit(event.target.value)}
            />
          </label>
          <label className="flex items-center gap-1">
            Trail
            <input
              aria-label="Trailing stop percent"
              className="w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
              type="number"
              min={0}
              max={100}
              value={trailingStop}
              onChange={(event) => setTrailingStop(event.target.value)}
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
          <span className="text-gray-500">Costs (bps, optional):</span>
          <label className="flex items-center gap-1">
            Fee
            <input
              aria-label="Fee bps"
              className="w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
              type="number"
              min={0}
              max={1000}
              value={feeBps}
              onChange={(event) => setFeeBps(event.target.value)}
            />
          </label>
          <label className="flex items-center gap-1">
            Slippage
            <input
              aria-label="Slippage bps"
              className="w-16 rounded border border-gray-700 bg-gray-800 px-2 py-1 text-gray-100"
              type="number"
              min={0}
              max={1000}
              value={slippageBps}
              onChange={(event) => setSlippageBps(event.target.value)}
            />
          </label>
        </div>
        {portfolios.length === 0 && (
          <p className="text-sm text-gray-500">
            No paper portfolios yet. Start one from a strategy above.
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {portfolios.map((portfolio) => {
            const detail = paperDetails[portfolio.id] ?? portfolio;
            const analytics = paperAnalytics[portfolio.id];
            const returnPct =
              portfolio.initial_equity > 0
                ? ((portfolio.equity - portfolio.initial_equity) /
                    portfolio.initial_equity) *
                  100
                : 0;
            return (
              <div
                key={portfolio.id}
                className="rounded-lg border border-gray-800 bg-gray-900 p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h4 className="text-sm font-medium text-gray-200">
                      {portfolio.name || portfolio.symbol}{" "}
                      <span className="text-xs text-gray-500">
                        {portfolio.symbol} {portfolio.interval}
                      </span>
                    </h4>
                    <p className="text-xs text-gray-500">
                      {portfolio.status} · mark{" "}
                      {portfolio.mark_price === null
                        ? "n/a"
                        : portfolio.mark_price.toFixed(2)}
                    </p>
                  </div>
                  <div className="flex gap-1">
                    <button
                      type="button"
                      onClick={() => void loadPaperDetail(portfolio.id)}
                      disabled={paperBusy === portfolio.id}
                      className="rounded bg-gray-800 px-2 py-1 text-xs text-gray-300 hover:bg-gray-700 disabled:opacity-50"
                    >
                      {paperBusy === portfolio.id ? "Loading…" : "Details"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void loadPaperAnalytics(portfolio.id)}
                      disabled={paperBusy === portfolio.id}
                      className="rounded bg-gray-800 px-2 py-1 text-xs text-gray-300 hover:bg-gray-700 disabled:opacity-50"
                    >
                      Analytics
                    </button>
                    {(['csv','json'] as const).map((fmt) => (
                      <button
                        key={fmt}
                        type="button"
                        onClick={async () => {
                          try {
                            const blob = await client.exportPaperPortfolio(portfolio.id, fmt);
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url; a.download = `paper-portfolio-${portfolio.id}.${fmt}`; a.click();
                            URL.revokeObjectURL(url);
                          } catch (err) { setError(err instanceof Error ? err.message : 'Export failed'); }
                        }}
                        className="rounded bg-gray-800 px-2 py-1 text-xs text-gray-300 hover:bg-gray-700"
                      >
                        Export {fmt.toUpperCase()}
                      </button>
                    ))}
                    {(['csv','json'] as const).map((fmt) => (
                      <button
                        key={`fills-${fmt}`}
                        type="button"
                        onClick={async () => {
                          try {
                            const blob = await client.exportPaperPortfolioFills(portfolio.id, fmt);
                            const url = URL.createObjectURL(blob);
                            const a = document.createElement('a');
                            a.href = url; a.download = `paper-fills-${portfolio.id}.${fmt}`; a.click();
                            URL.revokeObjectURL(url);
                          } catch (err) { setError(err instanceof Error ? err.message : 'Export failed'); }
                        }}
                        className="rounded bg-gray-800 px-2 py-1 text-xs text-gray-300 hover:bg-gray-700"
                      >
                        Fills {fmt.toUpperCase()}
                      </button>
                    ))}
                    <button
                      type="button"
                      onClick={() => void renamePaper(portfolio)}
                      disabled={paperBusy === portfolio.id}
                      className="rounded bg-gray-800 px-2 py-1 text-xs text-gray-300 hover:bg-gray-700 disabled:opacity-50"
                    >
                      Rename
                    </button>
                    <button
                      type="button"
                      onClick={() => void resetPaper(portfolio)}
                      disabled={paperBusy === portfolio.id}
                      className="rounded bg-gray-800 px-2 py-1 text-xs text-amber-300 hover:bg-gray-700 disabled:opacity-50"
                    >
                      Reset
                    </button>
                    <button
                      type="button"
                      onClick={() => void duplicatePaper(portfolio)}
                      disabled={paperBusy === portfolio.id}
                      className="rounded bg-gray-800 px-2 py-1 text-xs text-gray-300 hover:bg-gray-700 disabled:opacity-50"
                    >
                      Duplicate
                    </button>
                    {portfolio.status === "active" && (
                      <button
                        type="button"
                        onClick={() => void stopPaper(portfolio.id)}
                        disabled={paperBusy === portfolio.id}
                        className="rounded bg-gray-800 px-2 py-1 text-xs text-red-400 hover:bg-gray-700 disabled:opacity-50"
                      >
                        Stop
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => void deletePaper(portfolio)}
                      disabled={paperBusy === portfolio.id}
                      className="rounded bg-gray-800 px-2 py-1 text-xs text-red-400 hover:bg-gray-700 disabled:opacity-50"
                    >
                      Delete
                    </button>
                  </div>
                </div>
                <ExecutionQualityPanel portfolioId={portfolio.id} />
                <div className="mt-2 flex flex-wrap gap-4 text-xs">
                  <span className="text-gray-400">
                    Equity{" "}
                    <span className="font-mono text-gray-300">
                      {portfolio.equity.toFixed(2)}
                    </span>
                  </span>
                  <span className="text-gray-400">
                    Return{" "}
                    <span
                      className={
                        returnPct >= 0 ? "text-emerald-400" : "text-red-400"
                      }
                    >
                      {returnPct.toFixed(2)}%
                    </span>
                  </span>
                  <span className="text-gray-400">
                    Realized{" "}
                    <span className="font-mono text-gray-300">
                      {portfolio.realized_pnl.toFixed(2)}
                    </span>
                  </span>
                  <span className="text-gray-400">
                    Unrealized{" "}
                    <span className="font-mono text-gray-300">
                      {portfolio.unrealized_pnl.toFixed(2)}
                    </span>
                  </span>
                </div>
                {analytics && (
                  <div className="mt-3 rounded bg-gray-800/40 p-2 text-xs text-gray-400">
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <span className="text-gray-300">Analytics</span>
                      <div className="flex gap-2">
                        {(['csv','json'] as const).map((fmt) => (
                          <button
                            key={fmt}
                            type="button"
                            onClick={async () => {
                              try {
                                const blob = await client.exportPaperAnalytics(portfolio.id, fmt);
                                const url = URL.createObjectURL(blob);
                                const a = document.createElement('a');
                                a.href = url; a.download = `paper-analytics-${portfolio.id}.${fmt}`; a.click();
                                URL.revokeObjectURL(url);
                              } catch (err) { setError(err instanceof Error ? err.message : 'Export failed'); }
                            }}
                            className="rounded border border-gray-700 px-2 py-1 text-[10px] text-gray-300 hover:bg-gray-800"
                          >Export {fmt.toUpperCase()}</button>
                        ))}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-x-4 gap-y-1">
                      <span>
                        Trades{" "}
                        <span className="font-mono text-gray-200">
                          {analytics.closed_trades}
                        </span>
                      </span>
                      <span>
                        Win rate{" "}
                        <span className="font-mono text-gray-200">
                          {analytics.win_rate_pct === null
                            ? "—"
                            : `${analytics.win_rate_pct.toFixed(1)}%`}
                        </span>
                      </span>
                      <span>
                        Max DD{" "}
                        <span className="font-mono text-gray-200">
                          {analytics.max_drawdown_pct.toFixed(2)}%
                        </span>
                      </span>
                      <span>
                        Sharpe{" "}
                        <span className="font-mono text-gray-200">
                          {analytics.sharpe === null
                            ? "—"
                            : analytics.sharpe.toFixed(2)}
                        </span>
                      </span>
                      <span>
                        Avg R{" "}
                        <span className="font-mono text-gray-200">
                          {analytics.average_r === null
                            ? "—"
                            : analytics.average_r.toFixed(3)}
                        </span>
                      </span>
                      <span>
                        Fees{" "}
                        <span className="font-mono text-gray-200">
                          {(analytics.fees_paid ?? 0).toFixed(2)}
                        </span>
                      </span>
                      <span>
                        Slippage{" "}
                        <span className="font-mono text-gray-200">
                          {(analytics.slippage_paid ?? 0).toFixed(2)}
                        </span>
                      </span>
                      <span>
                        Alpha{" "}
                        <span className="font-mono text-gray-200">
                          {analytics.alpha_pct == null
                            ? "—"
                            : `${analytics.alpha_pct.toFixed(2)}%`}
                        </span>
                      </span>
                      <span>
                        Hold{" "}
                        <span className="font-mono text-gray-200">
                          {analytics.benchmark_return_pct == null
                            ? "—"
                            : `${analytics.benchmark_return_pct.toFixed(2)}%`}
                        </span>
                      </span>
                    </div>
                    {analytics.equity_curve.length > 1 && (
                      <EquitySparkline
                        points={analytics.equity_curve}
                        benchmark={analytics.benchmark_curve}
                      />
                    )}
                  </div>
                )}
                {portfolio.open_position && (
                  <p className="mt-2 text-xs text-gray-400">
                    Open long{" "}
                    <span className="font-mono">
                      {portfolio.open_position.size.toFixed(4)}
                    </span>{" "}
                    @ {portfolio.open_position.entry_price.toFixed(2)}
                  </p>
                )}
                {detail.fills.length > 0 && (
                  <ul className="mt-2 space-y-1 text-xs">
                    {detail.fills.slice(0, 5).map((fill) => (
                      <li
                        key={`${fill.fill_time_ms}-${fill.reason}`}
                        className="flex justify-between rounded bg-gray-800/40 px-2 py-0.5"
                      >
                        <span
                          className={
                            fill.side === "buy" ? "text-emerald-400" : "text-red-400"
                          }
                        >
                          {fill.side} {fill.reason}
                        </span>
                        <span className="font-mono text-gray-400">
                          {fill.size.toFixed(4)} @ {fill.price.toFixed(2)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
        </div>
        {portfolios.length > 0 && (
          <div className="mt-4">
            <PortfolioComparisonPanel portfolios={portfolios} />
          </div>
        )}
        <div className="mt-4">
          <PositionSizingPanel />
        </div>
      </div>
    </div>
  );
}
