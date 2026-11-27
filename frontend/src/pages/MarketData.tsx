import { useCallback, useEffect, useState } from "react";
import { client } from "../api/client";
import CandleChart from "../components/CandleChart";
import IndicatorChart, {
  type IndicatorChartSeries,
} from "../components/IndicatorChart";
import { downloadBlob, useCandleStream } from "../hooks/useCandleStream";
import type { Candle, IndicatorPoint, IndicatorSeries } from "../types";

const INTERVALS = ["1m", "5m", "1h", "1d"];

// Indicators share a scale when they are drawn together: price-scale series go
// on the candle chart, oscillators into one momentum pane, and MACD, volatility,
// and volume each get their own pane because their units differ.
type Pane = "price" | "momentum" | "macd" | "volatility" | "volume";

const INDICATOR_TYPES: {
  value: string;
  label: string;
  color: string;
  pane: Pane;
}[] = [
  { value: "sma", label: "SMA", color: "#a78bfa", pane: "price" },
  { value: "ema", label: "EMA", color: "#f472b6", pane: "price" },
  { value: "bb_upper", label: "BB Upper", color: "#f87171", pane: "price" },
  { value: "bb_middle", label: "BB Middle", color: "#94a3b8", pane: "price" },
  { value: "bb_lower", label: "BB Lower", color: "#fb923c", pane: "price" },
  { value: "vwap", label: "VWAP", color: "#f97316", pane: "price" },
  { value: "rsi", label: "RSI", color: "#e879f9", pane: "momentum" },
  { value: "stoch_k", label: "Stoch %K", color: "#4ade80", pane: "momentum" },
  { value: "stoch_d", label: "Stoch %D", color: "#facc15", pane: "momentum" },
  { value: "williams_r", label: "Williams %R", color: "#fb7185", pane: "momentum" },
  { value: "cci", label: "CCI", color: "#c084fc", pane: "momentum" },
  { value: "roc", label: "ROC", color: "#818cf8", pane: "momentum" },
  { value: "macd", label: "MACD", color: "#34d399", pane: "macd" },
  { value: "macd_signal", label: "MACD Signal", color: "#22d3ee", pane: "macd" },
  { value: "macd_histogram", label: "MACD Hist", color: "#60a5fa", pane: "macd" },
  { value: "atr", label: "ATR", color: "#38bdf8", pane: "volatility" },
  { value: "volatility", label: "Volatility", color: "#fbbf24", pane: "volatility" },
  { value: "obv", label: "OBV", color: "#2dd4bf", pane: "volume" },
];

const PANES: { id: Exclude<Pane, "price">; label: string }[] = [
  { id: "momentum", label: "Momentum" },
  { id: "macd", label: "MACD" },
  { id: "volatility", label: "Volatility" },
  { id: "volume", label: "On-balance volume" },
];

const DEFAULT_VISIBLE = new Set([
  "sma",
  "ema",
  "bb_upper",
  "bb_middle",
  "bb_lower",
  "rsi",
  "macd",
  "macd_signal",
  "atr",
]);

export default function MarketData() {
  const [symbols, setSymbols] = useState<string[]>([]);
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [interval_, setInterval_] = useState("1m");
  const [loadingCandles, setLoadingCandles] = useState(false);
  const [initialCandles, setInitialCandles] = useState<Candle[]>([]);
  const { candles, connected, reconnects } = useCandleStream(symbol, interval_, initialCandles);
  const [indicatorSeries, setIndicatorSeries] = useState<IndicatorSeries>({});
  const [visibleSeries, setVisibleSeries] = useState<Set<string>>(
    () => new Set(DEFAULT_VISIBLE),
  );
  const [loadingIndicators, setLoadingIndicators] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    client.listSymbols().then((r) => {
      setSymbols(r.symbols);
      if (r.symbols.length > 0) setSymbol(r.symbols[0]);
    });
  }, []);

  const loadCandles = useCallback(async () => {
    setLoadingCandles(true);
    setError(null);
    try {
      const r = await client.getCandles(symbol, interval_);
      setInitialCandles(r.candles);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load candles");
    } finally {
      setLoadingCandles(false);
    }
  }, [symbol, interval_]);

  const handleExport = useCallback(
    async (format: "csv" | "json") => {
      try {
        const blob = await client.exportCandles(symbol, interval_, format);
        downloadBlob(blob, `${symbol}_${interval_}_candles.${format}`);
      } catch (e) {
        setError(e instanceof Error ? e.message : "failed to export");
      }
    },
    [symbol, interval_],
  );

  // Every indicator is fetched in one request, so the page makes a single
  // indicator call per refresh no matter how many series are shown.
  const loadIndicators = useCallback(async () => {
    setLoadingIndicators(true);
    try {
      const r = await client.getIndicators(
        symbol,
        INDICATOR_TYPES.map((indicator) => indicator.value),
        interval_,
        14,
      );
      setIndicatorSeries(r.series);
    } catch {
      // Keep the previous series rather than blanking every pane on one failure.
    } finally {
      setLoadingIndicators(false);
    }
  }, [symbol, interval_]);

  useEffect(() => {
    if (!symbol) return;

    const refresh = () => {
      void loadCandles();
      void loadIndicators();
    };

    refresh();
    const timer = window.setInterval(refresh, 60_000);
    return () => window.clearInterval(timer);
  }, [loadCandles, loadIndicators, symbol, interval_]);

  const toggleSeries = (value: string) => {
    setVisibleSeries((previous) => {
      const next = new Set(previous);
      if (next.has(value)) next.delete(value);
      else next.add(value);
      return next;
    });
  };

  const selectedSeries = (pane: Pane): IndicatorChartSeries[] =>
    INDICATOR_TYPES.filter(
      (indicator) =>
        indicator.pane === pane && visibleSeries.has(indicator.value),
    )
      .map((indicator) => ({
        key: indicator.value,
        label: indicator.label,
        color: indicator.color,
        points: indicatorSeries[indicator.value] as IndicatorPoint[] | undefined,
      }))
      .filter((serie): serie is IndicatorChartSeries => (serie.points?.length ?? 0) > 0);

  const overlaySeries = selectedSeries("price");
  const visiblePanes = PANES.map((pane) => ({
    ...pane,
    series: selectedSeries(pane.id),
  })).filter((pane) => pane.series.length > 0);

  return (
    <div className="space-y-6 max-w-6xl">
      <div>
        <h2 className="text-xl font-bold">Market Data</h2>
        <p className="text-sm text-gray-500 mt-1">
          Candlestick chart and technical indicators
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <div>
          <label className="block text-xs text-gray-500 mb-1">Symbol</label>
          <select
            className="bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
          >
            {symbols.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>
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
        <div className="ml-auto flex items-end gap-1">
          <button
            onClick={() => handleExport("csv")}
            className="px-3 py-1.5 rounded text-xs font-medium bg-gray-800 text-gray-400 hover:bg-gray-700 transition-colors"
          >
            Export CSV
          </button>
          <button
            onClick={() => handleExport("json")}
            className="px-3 py-1.5 rounded text-xs font-medium bg-gray-800 text-gray-400 hover:bg-gray-700 transition-colors"
          >
            Export JSON
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-800 bg-red-900/20 p-3 text-sm text-red-400">
          {error}
        </div>
      )}

      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">
            Indicators — {symbol} ({interval_})
          </h3>
          <span className="text-xs text-gray-500">
            {overlaySeries.length} overlaid on price · 14-period
          </span>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {INDICATOR_TYPES.map((indicator) => (
            <label
              key={indicator.value}
              className="flex items-center gap-2 text-xs text-gray-300"
            >
              <input
                type="checkbox"
                checked={visibleSeries.has(indicator.value)}
                onChange={() => toggleSeries(indicator.value)}
                className="accent-violet-500"
              />
              <span
                aria-hidden="true"
                className="inline-block h-2 w-2 shrink-0 rounded-full"
                style={{ backgroundColor: indicator.color }}
              />
              {indicator.label}
            </label>
          ))}
        </div>
        <p className="mt-2 text-xs text-gray-500">
          Toggles only change what is drawn; all series come from the same
          request.
        </p>
      </div>

      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-medium text-gray-300">
            Candles — {symbol} ({interval_})
          </h3>
          <span
            aria-live="polite"
            className={`rounded-full px-2.5 py-1 text-xs ${
              connected
                ? "bg-green-900/40 text-green-300"
                : reconnects > 0
                  ? "bg-amber-900/40 text-amber-300"
                  : "bg-gray-800 text-gray-400"
            }`}
          >
            {connected ? "Live" : reconnects > 0 ? `Reconnecting · ${reconnects}` : "Offline"}
          </span>
        </div>
        {loadingCandles ? (
          <div className="flex h-64 items-center justify-center text-gray-500">
            Loading...
          </div>
        ) : (
          <CandleChart candles={candles} overlays={overlaySeries} />
        )}
      </div>

      {visiblePanes.map((pane) => (
        <div
          key={pane.id}
          className="rounded-lg border border-gray-800 bg-gray-900 p-4"
        >
          <h3 className="text-sm font-medium text-gray-300 mb-3">
            {pane.label} — {symbol} ({interval_})
          </h3>
          {loadingIndicators ? (
            <div className="flex h-44 items-center justify-center text-gray-500">
              Loading...
            </div>
          ) : (
            <IndicatorChart series={pane.series} />
          )}
        </div>
      ))}
    </div>
  );
}
