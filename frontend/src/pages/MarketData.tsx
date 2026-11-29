import { useCallback, useEffect, useState } from "react";
import { client } from "../api/client";
import CandleChart from "../components/CandleChart";
import IndicatorChart, {
  type IndicatorChartSeries,
} from "../components/IndicatorChart";
import SpreadChart from "../components/SpreadChart";
import { downloadBlob, useCandleStream } from "../hooks/useCandleStream";
import { MIN_BASELINE_POINTS, spreadStats, type SpreadStats } from "../lib/spread";
import type {
  Candle,
  IndicatorPoint,
  IndicatorSeries,
  LargePrint,
} from "../types";

const INTERVALS = ["1m", "5m", "1h", "1d"];

// Indicators share a scale when they are drawn together: price-scale series go
// on the candle chart, oscillators into one momentum pane, and MACD, volatility,
// and volume each get their own pane because their units differ.
type Pane =
  | "price"
  | "momentum"
  | "macd"
  | "volatility"
  | "volume"
  | "cvd"
  | "flow";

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
  { value: "cvd", label: "CVD", color: "#22d3ee", pane: "cvd" },
  { value: "taker_buy_ratio", label: "Taker buy %", color: "#4ade80", pane: "flow" },
];

const PANES: { id: Exclude<Pane, "price">; label: string }[] = [
  { id: "momentum", label: "Momentum" },
  { id: "macd", label: "MACD" },
  { id: "volatility", label: "Volatility" },
  { id: "volume", label: "On-balance volume" },
  { id: "cvd", label: "Cumulative volume delta" },
  { id: "flow", label: "Taker buy share" },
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
  "cvd",
  "taker_buy_ratio",
]);

export default function MarketData() {
  const [symbols, setSymbols] = useState<string[]>([]);
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [interval_, setInterval_] = useState("1m");
  const [loadingCandles, setLoadingCandles] = useState(false);
  const [initialCandles, setInitialCandles] = useState<Candle[]>([]);
  const { candles, connected, reconnects } = useCandleStream(symbol, interval_, initialCandles);
  const [quoteSymbol, setQuoteSymbol] = useState("");
  const [spread, setSpread] = useState<SpreadStats | null>(null);
  const [loadingSpread, setLoadingSpread] = useState(false);
  const [indicatorSeries, setIndicatorSeries] = useState<IndicatorSeries>({});
  const [visibleSeries, setVisibleSeries] = useState<Set<string>>(
    () => new Set(DEFAULT_VISIBLE),
  );
  const [loadingIndicators, setLoadingIndicators] = useState(false);
  const [prints, setPrints] = useState<LargePrint[]>([]);
  const [showPrints, setShowPrints] = useState(true);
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

  // Large prints are individual trades above the ingest threshold, so they are
  // fetched on their own rather than derived from a candle aggregate.
  const loadPrints = useCallback(async () => {
    try {
      const r = await client.getLargePrints(symbol);
      setPrints(r.prints);
    } catch {
      // Keep the previous markers rather than blanking the chart on one failure.
    }
  }, [symbol]);

  // The spread view reads the same tenant-scoped candle endpoint for both legs,
  // so the pair is always aligned by candle open time and never interpolated.
  const loadSpread = useCallback(async () => {
    if (!quoteSymbol || quoteSymbol === symbol) {
      setSpread(null);
      return;
    }
    setLoadingSpread(true);
    try {
      const [base, quote] = await Promise.all([
        client.getCandles(symbol, interval_),
        client.getCandles(quoteSymbol, interval_),
      ]);
      setSpread(spreadStats(base.candles, quote.candles));
    } catch (e) {
      setSpread(null);
      setError(e instanceof Error ? e.message : "failed to load the spread");
    } finally {
      setLoadingSpread(false);
    }
  }, [symbol, quoteSymbol, interval_]);

  useEffect(() => {
    if (!symbol) return;

    const refresh = () => {
      void loadCandles();
      void loadIndicators();
      void loadPrints();
    };

    refresh();
    const timer = window.setInterval(refresh, 60_000);
    return () => window.clearInterval(timer);
  }, [loadCandles, loadIndicators, loadPrints, symbol, interval_]);

  useEffect(() => {
    if (!symbol) return;

    void loadSpread();
    const timer = window.setInterval(() => void loadSpread(), 60_000);
    return () => window.clearInterval(timer);
  }, [loadSpread, symbol]);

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
            onChange={(e) => {
              setSymbol(e.target.value);
              if (quoteSymbol === e.target.value) setQuoteSymbol("");
            }}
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
          <label className="flex items-center gap-2 text-xs text-gray-400">
            <input
              type="checkbox"
              aria-label="Large prints"
              checked={showPrints}
              onChange={() => setShowPrints((previous) => !previous)}
              className="accent-violet-500"
            />
            Large prints
          </label>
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
          <CandleChart
            candles={candles}
            overlays={overlaySeries}
            prints={showPrints ? prints : []}
          />
        )}
      </div>

      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">
            Spread — {symbol}
            {quoteSymbol ? ` / ${quoteSymbol}` : ""} ({interval_})
          </h3>
          <div className="flex items-center gap-2">
            <label className="text-xs text-gray-500" htmlFor="quote-symbol">
              Quote venue
            </label>
            <select
              id="quote-symbol"
              aria-label="Quote symbol"
              className="bg-gray-800 border border-gray-700 rounded px-3 py-1.5 text-sm"
              value={quoteSymbol}
              onChange={(e) => setQuoteSymbol(e.target.value)}
            >
              <option value="">None</option>
              {symbols
                .filter((s) => s !== symbol)
                .map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
            </select>
          </div>
        </div>
        {!quoteSymbol ? (
          <p className="text-xs text-gray-500">
            Choose a quote venue to compare its closes with {symbol} in basis
            points. Only candle open times both venues have are compared.
          </p>
        ) : loadingSpread ? (
          <div className="flex h-56 items-center justify-center text-gray-500">
            Loading...
          </div>
        ) : !spread || spread.aligned === 0 ? (
          <p className="text-xs text-amber-400">
            No aligned candles for {symbol} / {quoteSymbol} in this window. Both
            venue series need a candle at the same open time.
          </p>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-4 text-xs text-gray-400">
              <span>
                Latest{" "}
                <strong className="font-mono text-gray-100">
                  {spread.current?.toFixed(2)} bps
                </strong>
              </span>
              <span>
                Percentile rank{" "}
                <strong className="font-mono text-gray-100">
                  {Math.round(spread.percentileRank ?? 0)}
                </strong>
                of the loaded window
              </span>
              <span>
                Band{" "}
                {spread.p10 !== null && spread.p90 !== null ? (
                  <strong className="font-mono text-gray-100">
                    p10–p90 {spread.p10.toFixed(1)} … {spread.p90.toFixed(1)} bps
                  </strong>
                ) : (
                  <span className="text-gray-500">
                    needs at least {MIN_BASELINE_POINTS} aligned candles
                  </span>
                )}
              </span>
            </div>
            <SpreadChart
              points={spread.points}
              band={
                spread.p10 !== null && spread.p90 !== null
                  ? { lower: spread.p10, upper: spread.p90 }
                  : null
              }
            />
            <p className="text-xs text-gray-500">
              {spread.aligned} aligned candles compared
              {spread.missing > 0
                ? ` · ${spread.missing} unaligned candles skipped`
                : ""}
              . The band is the p10–p90 of this loaded window, not a stored
              baseline.
            </p>
          </div>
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
