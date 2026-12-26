import { useCallback, useEffect, useMemo, useState } from "react";
import { client } from "../api/client";
import Sparkline from "../components/Sparkline";
import CorrelationPanel from "../components/CorrelationPanel";
import DivergenceRadarPanel from "../components/DivergenceRadarPanel";
import DataQualityPanel from "../components/DataQualityPanel";
import FundingArbitragePanel from "../components/FundingArbitragePanel";
import MomentumRotationPanel from "../components/MomentumRotationPanel";
import BreakoutPanel from "../components/BreakoutPanel";
import PatternStatsPanel from "../components/PatternStatsPanel";
import type { ScreenerRow, ScreenerScreen, ScreenerSnapshot } from "../types";

// Only intervals that can fill every return column inside the fixed window:
// a 7-day window of daily bars has no base candle for a 7-day return.
const INTERVALS = ["5m", "1h"];

// The page reads a fixed window so a refresh compares the same span; the API
// still accepts other lookbacks for non-UI clients.
const WINDOW_DAYS = 7;

type SortKey =
  | "symbol"
  | "return_1h_pct"
  | "return_24h_pct"
  | "return_7d_pct"
  | "rsi"
  | "atr_pct"
  | "volume_zscore";

const SORTS: { value: SortKey; label: string }[] = [
  { value: "return_24h_pct", label: "24h return" },
  { value: "return_1h_pct", label: "1h return" },
  { value: "return_7d_pct", label: "7d return" },
  { value: "rsi", label: "RSI" },
  { value: "atr_pct", label: "Volatility (ATR %)" },
  { value: "volume_zscore", label: "Volume z-score" },
  { value: "symbol", label: "Symbol" },
];

const BADGE_LABELS: Record<string, string> = {
  return: "Return σ",
  volume: "Volume σ",
};

function pct(value: number | null): string {
  if (value === null) return "—";
  const sign = value >= 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}%`;
}

function num(value: number | null, digits = 2): string {
  return value === null ? "—" : value.toFixed(digits);
}

function tone(value: number | null): string {
  if (value === null) return "text-gray-500";
  return value >= 0 ? "text-green-400" : "text-red-400";
}

/** Order rows for display. Nulls always sort last so gaps never fake a rank. */
function sortRows(
  rows: ScreenerRow[],
  key: SortKey,
  ascending: boolean,
): ScreenerRow[] {
  const direction = ascending ? 1 : -1;
  return [...rows].sort((left, right) => {
    if (key === "symbol") {
      return left.symbol.localeCompare(right.symbol) * direction;
    }
    const a = left[key];
    const b = right[key];
    if (a === null && b === null) return left.symbol.localeCompare(right.symbol);
    if (a === null) return 1;
    if (b === null) return -1;
    if (a === b) return left.symbol.localeCompare(right.symbol);
    return (a - b) * direction;
  });
}

export default function Screener() {
  const [interval_, setInterval_] = useState("1h");
  const [sigma, setSigma] = useState(2);
  const [snapshot, setSnapshot] = useState<ScreenerSnapshot | null>(null);
  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState<SortKey>("return_24h_pct");
  const [ascending, setAscending] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [screens, setScreens] = useState<ScreenerScreen[]>([]);
  const [selectedScreen, setSelectedScreen] = useState("");
  const [screenName, setScreenName] = useState("");
  const [screenError, setScreenError] = useState<string | null>(null);

  const loadScreens = useCallback(async () => {
    try {
      setScreens(await client.listScreenerScreens());
    } catch (e) {
      setScreenError(e instanceof Error ? e.message : "failed to load screens");
    }
  }, []);

  useEffect(() => {
    void loadScreens();
  }, [loadScreens]);

  const saveScreen = async () => {
    const name = screenName.trim();
    if (!name) return;
    setScreenError(null);
    try {
      await client.createScreenerScreen(name, {
        interval: interval_,
        days: WINDOW_DAYS,
        sigma,
        sort: sortKey,
        ascending,
      });
      setScreenName("");
      await loadScreens();
    } catch (e) {
      setScreenError(e instanceof Error ? e.message : "screen could not be saved");
    }
  };

  const applyScreen = () => {
    const screen = screens.find((row) => row.id === selectedScreen);
    if (!screen) return;
    const filters = screen.filters;
    if (typeof filters.interval === "string") setInterval_(filters.interval);
    if (typeof filters.sigma === "number") setSigma(filters.sigma);
    if (typeof filters.sort === "string") setSortKey(filters.sort as SortKey);
    if (typeof filters.ascending === "boolean") setAscending(filters.ascending);
  };

  const deleteScreen = async () => {
    if (!selectedScreen) return;
    setScreenError(null);
    try {
      await client.deleteScreenerScreen(selectedScreen);
      setSelectedScreen("");
      await loadScreens();
    } catch (e) {
      setScreenError(e instanceof Error ? e.message : "screen could not be deleted");
    }
  };

  const duplicateScreen = async () => {
    if (!selectedScreen) return;
    setScreenError(null);
    try {
      const { id } = await client.duplicateScreenerScreen(selectedScreen);
      await loadScreens();
      setSelectedScreen(id);
    } catch (e) {
      setScreenError(e instanceof Error ? e.message : "screen could not be duplicated");
    }
  };

  const renameScreen = async () => {
    const screen = screens.find((row) => row.id === selectedScreen);
    if (!screen) return;
    const next = window.prompt('Rename screen', screen.name);
    if (next === null) return;
    const name = next.trim();
    if (!name || name === screen.name) return;
    setScreenError(null);
    try {
      await client.renameScreenerScreen(screen.id, name);
      await loadScreens();
    } catch (e) {
      setScreenError(e instanceof Error ? e.message : 'screen could not be renamed');
    }
  };

  // One request per refresh returns every tracked symbol, so the page never
  // fans out into a call per row.
  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setSnapshot(await client.getScreener(interval_, WINDOW_DAYS, sigma));
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load the screener");
    } finally {
      setLoading(false);
    }
  }, [interval_, sigma]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 60_000);
    return () => window.clearInterval(timer);
  }, [load]);

  const exportSnapshot = async (format: 'csv' | 'json') => {
    setError(null);
    try {
      const blob = await client.exportScreener(interval_, WINDOW_DAYS, sigma, format);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `screener_${interval_}_${WINDOW_DAYS}d.${format}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'export failed');
    }
  };

  const rows = useMemo(() => {
    const needle = query.trim().toUpperCase();
    const filtered = (snapshot?.rows ?? []).filter((row) =>
      row.symbol.includes(needle),
    );
    return sortRows(filtered, sortKey, ascending);
  }, [snapshot, query, sortKey, ascending]);

  const anomalyCount = (snapshot?.rows ?? []).filter(
    (row) => row.anomalies.length > 0,
  ).length;

  return (
    <div className="space-y-6 max-w-6xl">
      <div>
        <h2 className="text-xl font-bold">Screener</h2>
        <p className="text-sm text-gray-500 mt-1">
          Relative strength, volatility, and anomalies across every tracked
          symbol, from one request
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-gray-800 bg-gray-900 p-3">
        <div>
          <label className="block text-xs text-gray-500 mb-1">Saved screens</label>
          <select
            aria-label="Saved screens"
            className="rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm"
            value={selectedScreen}
            onChange={(e) => setSelectedScreen(e.target.value)}
          >
            <option value="">Select a screen…</option>
            {screens.map((screen) => (
              <option key={screen.id} value={screen.id}>
                {screen.name}
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          onClick={applyScreen}
          disabled={!selectedScreen}
          className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 hover:bg-gray-700 disabled:opacity-50"
        >
          Load
        </button>
        <button
          type="button"
          onClick={() => void duplicateScreen()}
          disabled={!selectedScreen}
          className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 hover:bg-gray-700 disabled:opacity-50"
        >
          Duplicate
        </button>
        <button
          type="button"
          onClick={() => void renameScreen()}
          disabled={!selectedScreen}
          className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 hover:bg-gray-700 disabled:opacity-50"
        >
          Rename
        </button>
        <button
          type="button"
          onClick={() => void deleteScreen()}
          disabled={!selectedScreen}
          className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-red-400 hover:bg-gray-700 disabled:opacity-50"
        >
          Delete
        </button>
        <div>
          <label className="block text-xs text-gray-500 mb-1">
            Save current filters as
          </label>
          <input
            aria-label="Screen name"
            className="rounded border border-gray-700 bg-gray-800 px-2 py-1.5 text-sm"
            placeholder="e.g. 1h oversold"
            value={screenName}
            onChange={(e) => setScreenName(e.target.value)}
          />
        </div>
        <button
          type="button"
          onClick={() => void saveScreen()}
          disabled={!screenName.trim()}
          className="rounded bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-500 disabled:opacity-50"
        >
          Save screen
        </button>
        {screenError && <span className="text-xs text-red-400">{screenError}</span>}
      </div>

      <div className="flex flex-wrap items-end gap-4">
        <div>
          <label className="block text-xs text-gray-500 mb-1">Interval</label>
          <div className="flex gap-1">
            {INTERVALS.map((iv) => (
              <button
                key={iv}
                onClick={() => setInterval_(iv)}
                className={`px-3 py-1.5 rounded text-xs font-medium transition-colors ${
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
        <div>
          <label
            className="block text-xs text-gray-500 mb-1"
            htmlFor="anomaly-sigma"
          >
            Anomaly threshold (σ)
          </label>
          <input
            id="anomaly-sigma"
            type="number"
            min={0.5}
            max={5}
            step={0.5}
            value={sigma}
            onChange={(e) => {
              const next = Number(e.target.value);
              if (Number.isFinite(next)) {
                setSigma(Math.min(5, Math.max(0.5, next)));
              }
            }}
            className="w-24 rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs text-gray-500 mb-1" htmlFor="screener-search">
            Filter
          </label>
          <input
            id="screener-search"
            type="search"
            placeholder="Symbol"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-40 rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
          />
        </div>
        <div className="flex items-end gap-2">
          <button
            type="button"
            aria-label="Export screener CSV"
            onClick={() => void exportSnapshot('csv')}
            className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 hover:bg-gray-700"
          >
            Export CSV
          </button>
          <button
            type="button"
            aria-label="Export screener JSON"
            onClick={() => void exportSnapshot('json')}
            className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 hover:bg-gray-700"
          >
            Export JSON
          </button>
        </div>
        <div>
          <label className="block text-xs text-gray-500 mb-1" htmlFor="screener-sort">
            Sort by
          </label>
          <div className="flex gap-1">
            <select
              id="screener-sort"
              value={sortKey}
              onChange={(e) => setSortKey(e.target.value as SortKey)}
              className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
            >
              {SORTS.map((sort) => (
                <option key={sort.value} value={sort.value}>
                  {sort.label}
                </option>
              ))}
            </select>
            <button
              onClick={() => setAscending((previous) => !previous)}
              aria-label={ascending ? "Sort descending" : "Sort ascending"}
              className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-400 transition-colors hover:bg-gray-700"
            >
              {ascending ? "↑" : "↓"}
            </button>
          </div>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-800 bg-red-900/20 p-3 text-sm text-red-400">
          {error}
        </div>
      )}

      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">
            {rows.length} of {snapshot?.rows.length ?? 0} symbols ·{" "}
            {WINDOW_DAYS}-day window
          </h3>
          <span className="text-xs text-gray-500">
            {anomalyCount} flagged at ±{sigma}σ
          </span>
        </div>

        {loading && !snapshot ? (
          <div className="flex h-40 items-center justify-center text-gray-500">
            Loading...
          </div>
        ) : rows.length === 0 ? (
          <p className="text-sm text-gray-500">
            No symbols match this filter in the current window.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead>
                <tr className="border-b border-gray-800 text-left text-xs uppercase tracking-wider text-gray-500">
                  <th className="py-2 pr-3">Symbol</th>
                  <th className="px-3 py-2">Trend</th>
                  <th className="px-3 py-2 text-right">Price</th>
                  <th className="px-3 py-2 text-right">1h</th>
                  <th className="px-3 py-2 text-right">24h</th>
                  <th className="px-3 py-2 text-right">7d</th>
                  <th className="px-3 py-2 text-right">RSI</th>
                  <th className="px-3 py-2 text-right">ATR %</th>
                  <th className="px-3 py-2 text-right">Vol σ</th>
                  <th className="py-2 pl-3">Flags</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={row.symbol}
                    className="border-b border-gray-800/60 last:border-0"
                  >
                    <td className="py-2 pr-3 font-mono text-gray-200">
                      {row.symbol}
                    </td>
                    <td className="px-3 py-2">
                      <Sparkline
                        values={row.sparkline}
                        positive={
                          row.return_24h_pct === null
                            ? null
                            : row.return_24h_pct >= 0
                        }
                      />
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-gray-200">
                      {row.close.toFixed(2)}
                    </td>
                    <td className={`px-3 py-2 text-right font-mono ${tone(row.return_1h_pct)}`}>
                      {pct(row.return_1h_pct)}
                    </td>
                    <td className={`px-3 py-2 text-right font-mono ${tone(row.return_24h_pct)}`}>
                      {pct(row.return_24h_pct)}
                    </td>
                    <td className={`px-3 py-2 text-right font-mono ${tone(row.return_7d_pct)}`}>
                      {pct(row.return_7d_pct)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-gray-300">
                      {num(row.rsi, 1)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-gray-300">
                      {num(row.atr_pct)}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-gray-300">
                      {num(row.volume_zscore, 1)}
                    </td>
                    <td className="py-2 pl-3">
                      <div className="flex flex-wrap gap-1">
                        {row.anomalies.map((anomaly) => (
                          <span
                            key={anomaly}
                            title={`${anomaly === "return" ? "24-hour return" : "Latest volume"} is at least ${sigma}σ from this symbol's own recent distribution`}
                            className="rounded-full bg-amber-900/40 px-2 py-0.5 text-xs text-amber-300"
                          >
                            {BADGE_LABELS[anomaly] ?? anomaly}
                          </span>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <p className="mt-3 text-xs text-gray-500">
          Anomalies compare each symbol with its own recent distribution, not
          with other symbols. A blank cell means the window does not hold enough
          bars for that metric.
        </p>
      </div>

      <DataQualityPanel interval={interval_} />
      <MomentumRotationPanel interval={interval_} />
      <BreakoutPanel interval={interval_} />
      <FundingArbitragePanel />
      <PatternStatsPanel interval={interval_} />
      <DivergenceRadarPanel interval={interval_} />
      <CorrelationPanel interval={interval_} days={WINDOW_DAYS} />
    </div>
  );
}
