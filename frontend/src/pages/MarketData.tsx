import { useCallback, useEffect, useState } from "react";
import { client } from "../api/client";
import CandleChart from "../components/CandleChart";
import ChartDescription from "../components/ChartDescription";
import DepthPanel from "../components/DepthPanel";
import LiquidationTape from "../components/LiquidationTape";
import LiquidationHeatmap from "../components/LiquidationHeatmap";
import NotesPanel from "../components/NotesPanel";
import OrderFlowPanel from "../components/OrderFlowPanel";
import RiskPanel from "../components/RiskPanel";
import SeasonalityPanel from "../components/SeasonalityPanel";
import MtfAlignmentPanel from "../components/MtfAlignmentPanel";
import PriceActionPanel, {
  type PriceActionOverlays,
} from "../components/PriceActionPanel";
import RegimePanel from "../components/RegimePanel";
import FundingPanel from "../components/FundingPanel";
import JournalInsightsPanel from "../components/JournalInsightsPanel";
import SmcPanel from "../components/SmcPanel";
import FibonacciPanel from "../components/FibonacciPanel";
import SessionsPanel from "../components/SessionsPanel";
import MonteCarloPanel from "../components/MonteCarloPanel";
import HurstPanel from "../components/HurstPanel";
import LiquidityPanel from "../components/LiquidityPanel";
import VolatilityConePanel from "../components/VolatilityConePanel";
import ChartTypesPanel from "../components/ChartTypesPanel";
import CascadesPanel from "../components/CascadesPanel";
import KalmanPanel from "../components/KalmanPanel";
import GarchPanel from "../components/GarchPanel";
import VpinPanel from "../components/VpinPanel";
import KyleLambdaPanel from "../components/KyleLambdaPanel";
import HalfLifePanel from "../components/HalfLifePanel";
import EntropyPanel from "../components/EntropyPanel";
import MarkovRegimePanel from "../components/MarkovRegimePanel";
import CointegrationPanel from "../components/CointegrationPanel";
import LeadLagPanel from "../components/LeadLagPanel";
import BookImbalancePanel from "../components/BookImbalancePanel";
import VolumeProfilePanel from "../components/VolumeProfilePanel";
import SymbolComparePanel from "../components/SymbolComparePanel";
import BasisPanel from "../components/BasisPanel";
import IndicatorChart, {
  type IndicatorChartSeries,
} from "../components/IndicatorChart";
import SpreadChart from "../components/SpreadChart";
import { downloadBlob, useCandleStream } from "../hooks/useCandleStream";
import { MIN_BASELINE_POINTS, spreadStats, type SpreadStats } from "../lib/spread";
import { anchoredVwapOverlays } from "../lib/anchoredVwap";
import { priceActionForSeries } from "../lib/priceActionOverlays";
import type {
  AlertTriggerMarker,
  AnchoredVwapSeries,
  Candle,
  CandlePattern,
  ChartNote,
  ChartWorkspace,
  IndicatorPoint,
  IndicatorSeries,
  ChartAnalysis,
  LargePrint,
  PaperFillMarker,
  PriceActionReport,
  PriceLevel,
  SmcReport,
  FibonacciReport,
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
  description: string;
}[] = [
  { value: "sma", label: "SMA", color: "#a78bfa", pane: "price", description: "Smooths recent prices into an average to make the overall trend easier to see." },
  { value: "ema", label: "EMA", color: "#f472b6", pane: "price", description: "A moving average that gives more weight to recent prices, so it reacts faster to changes." },
  { value: "bb_upper", label: "BB Upper", color: "#f87171", pane: "price", description: "The upper Bollinger Band marks the high side of a price range that expands and contracts with volatility." },
  { value: "bb_middle", label: "BB Middle", color: "#94a3b8", pane: "price", description: "The middle Bollinger Band is a moving average used as the center of the price range." },
  { value: "bb_lower", label: "BB Lower", color: "#fb923c", pane: "price", description: "The lower Bollinger Band marks the low side of a price range that expands and contracts with volatility." },
  { value: "vwap", label: "VWAP", color: "#f97316", pane: "price", description: "Shows the average traded price, giving more influence to periods with more trading volume." },
  { value: "rsi", label: "RSI", color: "#e879f9", pane: "momentum", description: "Measures how quickly prices have risen or fallen to help spot strong moves or possible turning points." },
  { value: "stoch_k", label: "Stoch %K", color: "#4ade80", pane: "momentum", description: "Shows where the latest price sits within its recent high-to-low range." },
  { value: "stoch_d", label: "Stoch %D", color: "#facc15", pane: "momentum", description: "A smoothed version of Stochastic %K that makes its direction easier to follow." },
  { value: "williams_r", label: "Williams %R", color: "#fb7185", pane: "momentum", description: "Shows whether price is near the top or bottom of its recent range." },
  { value: "cci", label: "CCI", color: "#c084fc", pane: "momentum", description: "Shows how far price has moved from its recent average, which can highlight unusually strong moves." },
  { value: "roc", label: "ROC", color: "#818cf8", pane: "momentum", description: "Measures the percentage change in price over a set number of candles." },
  { value: "macd", label: "MACD", color: "#34d399", pane: "macd", description: "Compares two moving averages to show changes in trend direction and momentum." },
  { value: "macd_signal", label: "MACD Signal", color: "#22d3ee", pane: "macd", description: "A smoothed MACD line that helps show when momentum may be changing direction." },
  { value: "macd_histogram", label: "MACD Hist", color: "#60a5fa", pane: "macd", description: "Shows the gap between MACD and its signal line; a growing gap means momentum is building." },
  { value: "atr", label: "ATR", color: "#38bdf8", pane: "volatility", description: "Estimates how much price typically moves per candle, without indicating whether it moves up or down." },
  { value: "volatility", label: "Volatility", color: "#fbbf24", pane: "volatility", description: "Shows how much recent prices have varied; higher values mean larger price swings." },
  { value: "obv", label: "OBV", color: "#2dd4bf", pane: "volume", description: "Adds volume on rising candles and subtracts it on falling candles to show buying or selling pressure over time." },
  { value: "cvd", label: "CVD", color: "#22d3ee", pane: "cvd", description: "Tracks the running difference between aggressive buy volume and aggressive sell volume." },
  { value: "taker_buy_ratio", label: "Taker buy %", color: "#4ade80", pane: "flow", description: "Shows the share of trading volume from buyers who matched existing sell orders." },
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

const PANE_DESCRIPTIONS: Record<Exclude<Pane, "price">, string> = {
  momentum: "These lines compare recent price movement with its own range or average. They can help show whether a move is gaining strength or may be stretched.",
  macd: "MACD compares faster and slower moving averages. The lines and histogram help show changes in trend direction and momentum.",
  volatility: "These lines show how much prices are moving. Higher readings mean larger swings; they do not predict whether price will rise or fall.",
  volume: "On-balance volume adds trading volume on rising candles and subtracts it on falling candles to show buying or selling pressure over time.",
  cvd: "Cumulative volume delta tracks the running difference between aggressive buying and selling volume.",
  flow: "This chart shows the share of volume from buyers who matched existing sell orders, giving a view of short-term trade flow.",
};

const CHART_DESCRIPTIONS = {
  candles: "Each candle summarizes the opening, highest, lowest, and closing price for one time interval. The line follows closing prices; volume bars show how much traded. Enabled indicators and large trades can also appear on the chart.",
  spread: "Compares the closing prices of the selected symbols at times when both have a candle. The line is their price difference in basis points; the shaded band, when available, shows the middle 80% of differences in the loaded data.",
};

const descriptionButtonClass = "rounded border border-gray-700 px-2.5 py-1 text-xs text-gray-300 transition-colors hover:border-violet-500 hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-violet-400";

export default function MarketData() {
  const [symbols, setSymbols] = useState<string[]>([]);
  const [symbol, setSymbol] = useState(() => {
    // The command palette deep-links to /market-data?symbol=ETHUSDT.
    const fromUrl = new URLSearchParams(window.location.search).get("symbol");
    return fromUrl ? fromUrl.trim().toUpperCase() : "BTCUSDT";
  });
  // The palette can also switch the symbol while Market Data is already open.
  useEffect(() => {
    const onSetSymbol = (event: Event) => {
      const next = (event as CustomEvent<string>).detail;
      if (typeof next === "string" && next.trim()) {
        setSymbol(next.trim().toUpperCase());
      }
    };
    window.addEventListener("cryptoscope:set-symbol", onSetSymbol);
    return () => window.removeEventListener("cryptoscope:set-symbol", onSetSymbol);
  }, []);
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
  const [priceLevels, setPriceLevels] = useState<PriceLevel[]>([]);
  const [smcReport, setSmcReport] = useState<SmcReport | null>(null);
  const [smcError, setSmcError] = useState<string | null>(null);
  const [fibonacciReport, setFibonacciReport] = useState<FibonacciReport | null>(null);
  const [fibonacciError, setFibonacciError] = useState<string | null>(null);
  const [anchoredVwap, setAnchoredVwap] = useState<AnchoredVwapSeries | null>(null);
  const [showAnchoredVwap, setShowAnchoredVwap] = useState(false);
  const [candlePatterns, setCandlePatterns] = useState<CandlePattern[]>([]);
  const [showPatterns, setShowPatterns] = useState(true);
  const [chartNotes, setChartNotes] = useState<ChartNote[]>([]);
  // Bumped after every note reload so the insights card re-reads its totals.
  const [notesVersion, setNotesVersion] = useState(0);
  const [showPrints, setShowPrints] = useState(true);
  // Paper fills are a tenant-owned overlay, so they default to off and are
  // fetched only while shown.
  const [paperFills, setPaperFills] = useState<PaperFillMarker[]>([]);
  const [showPaperFills, setShowPaperFills] = useState(false);
  // Alert triggers are tenant-owned, so they default to off and are fetched
  // only while the overlay is shown, bounded to the chart's candle window.
  const [alertTriggers, setAlertTriggers] = useState<AlertTriggerMarker[]>([]);
  const [showAlertTriggers, setShowAlertTriggers] = useState(false);
  // The report feeds both the panel and the chart overlays, so the page
  // owns the fetch and the overlay toggles.
  const [priceAction, setPriceAction] = useState<PriceActionReport | null>(null);
  const [priceActionError, setPriceActionError] = useState<string | null>(null);
  // A report from another series must never be drawn on these candles.
  const paForSeries = priceActionForSeries(priceAction, symbol, interval_);
  const [paOverlays, setPaOverlays] = useState<PriceActionOverlays>({
    swings: true,
    breaks: true,
    trendlines: true,
    patterns: true,
  });
  const [error, setError] = useState<string | null>(null);
  const [activeDescription, setActiveDescription] = useState<{ title: string; text: string } | null>(null);
  const [analysisOpen, setAnalysisOpen] = useState(false);
  const [analysisMode, setAnalysisMode] = useState<"answer" | "history">("answer");
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<ChartAnalysis | null>(null);
  const [analysisHistory, setAnalysisHistory] = useState<ChartAnalysis[]>([]);
  const [workspaces, setWorkspaces] = useState<ChartWorkspace[]>([]);
  const [workspaceName, setWorkspaceName] = useState("");
  const [workspaceToApply, setWorkspaceToApply] = useState("");
  const [workspaceMessage, setWorkspaceMessage] = useState<string | null>(null);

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

  // Paper fills come from the tenant's paper portfolios, so they are fetched
  // only while the overlay is on; a failure keeps the previous markers.
  const loadPaperFills = useCallback(async () => {
    try {
      setPaperFills(await client.getPaperFills(symbol));
    } catch {
      // Keep the previous markers.
    }
  }, [symbol]);

  const loadAlertTriggers = useCallback(async () => {
    const fromMs = initialCandles[0]?.open_time_ms;
    const toMs = initialCandles[initialCandles.length - 1]?.open_time_ms;
    try {
      const report = await client.listTriggerMarkers(symbol, {
        from_ms: fromMs,
        to_ms: toMs === undefined ? undefined : toMs + 60_000,
      });
      setAlertTriggers(report.markers);
    } catch {
      // Keep the previous markers on a transient failure.
    }
  }, [symbol, initialCandles]);

  // Support and resistance levels are clustered from the same candle series
  // the chart draws; a failure keeps the previous lines instead of clearing them.
  const loadLevels = useCallback(async () => {
    try {
      const r = await client.getLevels(symbol, interval_);
      setPriceLevels(r.levels);
    } catch {
      // Keep the previous levels rather than blanking the chart on one failure.
    }
  }, [symbol, interval_]);

  // Pattern hits are read from the same candle window; a failure keeps the
  // previous markers instead of blanking them.
  const loadPatterns = useCallback(async () => {
    try {
      const r = await client.getPatterns(symbol, interval_);
      setCandlePatterns(r.patterns);
    } catch {
      // Keep the previous markers.
    }
  }, [symbol, interval_]);

  // Smart-money zones are read from the same window; the last good report
  // stays on screen when one read fails.
  const loadSmc = useCallback(async () => {
    try {
      const r = await client.getSmc(symbol, interval_);
      setSmcReport(r);
      setSmcError(null);
    } catch (cause) {
      setSmcError(cause instanceof Error ? cause.message : "failed to load structure");
    }
  }, [symbol, interval_]);

  // The Fibonacci ladder is anchored to the newest confirmed swing; a failure
  // keeps the previous ladder and lines.
  const loadFibonacci = useCallback(async () => {
    try {
      const r = await client.getFibonacci(symbol, interval_);
      setFibonacciReport(r);
      setFibonacciError(null);
    } catch (cause) {
      setFibonacciError(cause instanceof Error ? cause.message : "failed to load fibonacci");
    }
  }, [symbol, interval_]);

  // Journal notes are tenant configuration for this series; a failure keeps
  // the previous list instead of clearing the markers.
  const loadNotes = useCallback(async () => {
    try {
      setChartNotes(await client.listChartNotes(symbol, interval_));
      // The insights card aggregates the whole journal, so it re-reads after
      // any change rather than guessing from the visible series' list.
      setNotesVersion((previous) => previous + 1);
    } catch {
      // Keep the previous notes.
    }
  }, [symbol, interval_]);

  // Anchored VWAP is an extra read on the same candles; it is fetched only
  // while the overlay is enabled, and a failure keeps the previous series.
  const loadAnchoredVwap = useCallback(async () => {
    try {
      setAnchoredVwap(await client.getAnchoredVwap(symbol, interval_));
    } catch {
      // Keep the previous bands rather than blanking the chart on one failure.
    }
  }, [symbol, interval_]);

  // Structure, patterns, trendlines, and MTF alignment for the current
  // series; the last good report stays when one read fails.
  const loadPriceAction = useCallback(async () => {
    try {
      const r = await client.getPriceAction(symbol, interval_);
      setPriceAction(r);
      setPriceActionError(null);
    } catch (cause) {
      setPriceActionError(
        cause instanceof Error ? cause.message : "failed to load price action",
      );
    }
  }, [symbol, interval_]);

  useEffect(() => {
    if (!showAnchoredVwap || !symbol) return;
    void loadAnchoredVwap();
    const timer = window.setInterval(() => void loadAnchoredVwap(), 60_000);
    return () => window.clearInterval(timer);
  }, [showAnchoredVwap, loadAnchoredVwap, symbol]);

  useEffect(() => {
    if (!showPaperFills || !symbol) return;
    void loadPaperFills();
    const timer = window.setInterval(() => void loadPaperFills(), 60_000);
    return () => window.clearInterval(timer);
  }, [showPaperFills, loadPaperFills, symbol]);

  useEffect(() => {
    if (!showAlertTriggers || !symbol) return;
    void loadAlertTriggers();
    const timer = window.setInterval(() => void loadAlertTriggers(), 60_000);
    return () => window.clearInterval(timer);
  }, [showAlertTriggers, loadAlertTriggers, symbol]);

  // Saved views are tenant configuration; a failed list keeps the previous
  // options instead of clearing the picker.
  const loadWorkspaces = useCallback(async () => {
    try {
      setWorkspaces(await client.listChartWorkspaces());
    } catch {
      // Keep the previous list.
    }
  }, []);

  useEffect(() => {
    void loadWorkspaces();
  }, [loadWorkspaces]);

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
      void loadLevels();
      void loadPatterns();
      void loadSmc();
      void loadFibonacci();
      void loadNotes();
      void loadPriceAction();
    };

    refresh();
    const timer = window.setInterval(refresh, 60_000);
    return () => window.clearInterval(timer);
  }, [loadCandles, loadIndicators, loadPrints, loadLevels, loadPatterns, loadSmc, loadFibonacci, loadNotes, loadPriceAction, symbol, interval_]);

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

  const saveWorkspace = async () => {
    const name = workspaceName.trim();
    if (!name) return;
    try {
      await client.createChartWorkspace({
        name,
        symbol,
        interval: interval_,
        indicators: [...visibleSeries],
      });
      setWorkspaceName("");
      setWorkspaceMessage(`Saved “${name}”`);
      await loadWorkspaces();
    } catch (e) {
      setWorkspaceMessage(e instanceof Error ? e.message : "Could not save workspace");
    }
  };

  const applyWorkspace = () => {
    const workspace = workspaces.find((w) => w.id === workspaceToApply);
    if (!workspace) return;
    setSymbol(workspace.symbol);
    setInterval_(workspace.interval);
    setVisibleSeries(new Set(workspace.indicators));
    setWorkspaceMessage(`Applied “${workspace.name}”`);
  };

  const renameWorkspace = async () => {
    if (!workspaceToApply) return;
    const workspace = workspaces.find((w) => w.id === workspaceToApply);
    const name = window.prompt('Rename workspace', workspace?.name ?? '');
    if (name == null) return;
    const trimmed = name.trim();
    if (!trimmed) return;
    try {
      const updated = await client.renameChartWorkspace(workspaceToApply, trimmed);
      setWorkspaceMessage(`Renamed to “${updated.name}”`);
      await loadWorkspaces();
    } catch (e) {
      setWorkspaceMessage(e instanceof Error ? e.message : 'Could not rename workspace');
    }
  };

  const duplicateWorkspace = async () => {
    if (!workspaceToApply) return;
    try {
      const created = await client.duplicateChartWorkspace(workspaceToApply);
      setWorkspaceToApply(created.id);
      setWorkspaceMessage('Workspace duplicated');
      await loadWorkspaces();
    } catch (e) {
      setWorkspaceMessage(e instanceof Error ? e.message : 'Could not duplicate workspace');
    }
  };

  const deleteWorkspace = async () => {
    if (!workspaceToApply) return;
    try {
      await client.deleteChartWorkspace(workspaceToApply);
      setWorkspaceToApply("");
      setWorkspaceMessage("Workspace deleted");
      await loadWorkspaces();
    } catch (e) {
      setWorkspaceMessage(e instanceof Error ? e.message : "Could not delete workspace");
    }
  };

  const askAi = async () => {
    setAnalysisOpen(true);
    setAnalysisMode("answer");
    setAnalysisLoading(true);
    setAnalysisError(null);
    setAnalysis(null);
    try {
      const relevantIndicators = Object.fromEntries(
        [...visibleSeries].filter((key) => indicatorSeries[key]?.length)
          .map((key) => [key, indicatorSeries[key]]),
      );
      setAnalysis(await client.createChartAnalysis({
        chart_id: "candles", symbol, interval: interval_,
        candles: candles.slice(-500), indicators: relevantIndicators,
      }));
    } catch (e) {
      setAnalysisError(e instanceof Error ? e.message : "Could not analyze this chart");
    } finally {
      setAnalysisLoading(false);
    }
  };

  const showAnalysisHistory = async () => {
    setAnalysisOpen(true);
    setAnalysisMode("history");
    setAnalysisLoading(true);
    setAnalysisError(null);
    try {
      setAnalysisHistory(await client.listChartAnalyses("candles", symbol, interval_));
    } catch (e) {
      setAnalysisError(e instanceof Error ? e.message : "Could not load analysis history");
    } finally {
      setAnalysisLoading(false);
    }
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
  const latestCandle = candles[candles.length - 1] ?? null;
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

      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-gray-800 bg-gray-900 p-3">
        <span className="mr-1 text-xs font-medium text-gray-400">Workspace</span>
        <input
          aria-label="Workspace name"
          placeholder="Name this view"
          value={workspaceName}
          onChange={(e) => setWorkspaceName(e.target.value)}
          className="w-40 rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
        />
        <button
          type="button"
          onClick={() => void saveWorkspace()}
          disabled={!workspaceName.trim()}
          className="rounded bg-violet-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-violet-500 disabled:opacity-50"
        >
          Save
        </button>
        <select
          aria-label="Saved workspaces"
          value={workspaceToApply}
          onChange={(e) => setWorkspaceToApply(e.target.value)}
          className="rounded border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm"
        >
          <option value="">Saved views…</option>
          {workspaces.map((workspace) => (
            <option key={workspace.id} value={workspace.id}>
              {workspace.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={applyWorkspace}
          disabled={!workspaceToApply}
          className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 transition-colors hover:bg-gray-700 disabled:opacity-50"
        >
          Apply
        </button>
        <button
          type="button"
          onClick={() => void renameWorkspace()}
          disabled={!workspaceToApply}
          className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 transition-colors hover:bg-gray-700 disabled:opacity-50"
        >
          Rename
        </button>
        <button
          type="button"
          onClick={() => void duplicateWorkspace()}
          disabled={!workspaceToApply}
          className="rounded bg-gray-800 px-3 py-1.5 text-xs font-medium text-gray-300 transition-colors hover:bg-gray-700 disabled:opacity-50"
        >
          Duplicate
        </button>
        <button
          type="button"
          onClick={() => void deleteWorkspace()}
          disabled={!workspaceToApply}
          className="rounded border border-rose-900 px-3 py-1.5 text-xs font-medium text-rose-300 transition-colors hover:bg-rose-950/60 disabled:opacity-50"
        >
          Delete
        </button>
        {workspaceMessage && (
          <span role="status" className="text-xs text-gray-400">
            {workspaceMessage}
          </span>
        )}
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
              className="group relative flex items-center gap-2 text-xs text-gray-300"
            >
              <input
                type="checkbox"
                aria-label={indicator.label}
                aria-describedby={`indicator-hint-${indicator.value}`}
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
              <span
                id={`indicator-hint-${indicator.value}`}
                role="tooltip"
                className="pointer-events-none absolute left-0 top-full z-20 mt-2 hidden w-56 rounded-md border border-gray-700 bg-gray-950 px-3 py-2 text-left text-xs font-normal leading-5 text-gray-200 shadow-xl group-hover:block group-focus-within:block"
              >
                {indicator.description}
              </span>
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
          <div className="flex items-center gap-2">
            <button type="button" className={descriptionButtonClass} onClick={() => setActiveDescription({ title: "Candlestick chart", text: CHART_DESCRIPTIONS.candles })}>Description</button>
            <button type="button" className={descriptionButtonClass} onClick={() => void askAi()} disabled={analysisLoading || candles.length < 5}>Ask AI</button>
            <button type="button" className={descriptionButtonClass} onClick={() => void showAnalysisHistory()}>History</button>
          </div>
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
          <label className="flex items-center gap-2 text-xs text-gray-400">
            <input
              type="checkbox"
              aria-label="Paper fills"
              checked={showPaperFills}
              onChange={() => setShowPaperFills((previous) => !previous)}
              className="accent-violet-500"
            />
            Paper fills
          </label>
          <label className="flex items-center gap-2 text-xs text-gray-400">
            <input
              type="checkbox"
              aria-label="Alert triggers"
              checked={showAlertTriggers}
              onChange={() => setShowAlertTriggers((previous) => !previous)}
              className="accent-violet-500"
            />
            Alert triggers
          </label>
          <label className="flex items-center gap-2 text-xs text-gray-400">
            <input
              type="checkbox"
              aria-label="Anchored VWAP"
              checked={showAnchoredVwap}
              onChange={() => setShowAnchoredVwap((previous) => !previous)}
              className="accent-violet-500"
            />
            Anchored VWAP
          </label>
          <label className="flex items-center gap-2 text-xs text-gray-400">
            <input
              type="checkbox"
              aria-label="Candlestick patterns"
              checked={showPatterns}
              onChange={() => setShowPatterns((previous) => !previous)}
              className="accent-violet-500"
            />
            Patterns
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
            overlays={[
              ...overlaySeries,
              ...(showAnchoredVwap ? anchoredVwapOverlays(anchoredVwap) : []),
            ]}
            prints={showPrints ? prints : []}
            paperFills={showPaperFills ? paperFills : []}
            alertTriggers={showAlertTriggers ? alertTriggers : []}
            levels={priceLevels}
            patterns={showPatterns ? candlePatterns : []}
            notes={chartNotes}
            zones={
              smcReport
                ? smcReport.fvgs
                    .filter((gap) => !gap.mitigated)
                    .slice(-8)
                    .map((gap) => ({
                      kind: gap.kind,
                      top: gap.top,
                      bottom: gap.bottom,
                    }))
                : []
            }
            fibLevels={fibonacciReport?.levels ?? []}
            paSwings={paOverlays.swings ? paForSeries?.structure.swings : []}
            paEvents={paOverlays.breaks ? paForSeries?.structure.events : []}
            paTrendlines={paOverlays.trendlines ? paForSeries?.trendlines : []}
            paPatterns={paOverlays.patterns ? paForSeries?.patterns : []}
          />
        )}
        {showPatterns && candlePatterns.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-gray-500">
            <span>Recent patterns:</span>
            {candlePatterns
              .slice(-5)
              .reverse()
              .map((hit) => (
                <span
                  key={`${hit.open_time_ms}-${hit.pattern}`}
                  className="rounded bg-gray-800 px-2 py-0.5 text-gray-300"
                >
                  {hit.pattern.replaceAll("_", " ")} ·{" "}
                  {new Date(hit.open_time_ms).toLocaleTimeString()}
                </span>
              ))}
          </div>
        )}
      </div>

      <DepthPanel symbol={symbol} />
      <LiquidationTape symbol={symbol} />
      <LiquidationHeatmap symbol={symbol} />
      <VolumeProfilePanel symbol={symbol} interval={interval_} />
      <SymbolComparePanel defaultSymbols={[symbol, symbol === 'BTCUSDT' ? 'ETHUSDT' : 'BTCUSDT']} interval={interval_} />

      <BasisPanel symbolA={symbol} symbolBDefault={symbol === 'BTCUSDT' ? 'ETHUSDT' : 'BTCUSDT'} interval={interval_} />
      <OrderFlowPanel symbol={symbol} interval={interval_} />
      <RiskPanel symbol={symbol} interval={interval_} />
      <SeasonalityPanel symbol={symbol} interval={interval_} />
      <SmcPanel report={smcReport} error={smcError} />
      <FibonacciPanel report={fibonacciReport} error={fibonacciError} />
      <PriceActionPanel
        report={paForSeries}
        error={priceActionError}
        overlays={paOverlays}
        onOverlaysChange={setPaOverlays}
      />
      <SessionsPanel symbol={symbol} interval={interval_} />
      <MonteCarloPanel symbol={symbol} interval={interval_} />
      <HurstPanel symbol={symbol} interval={interval_} />
      <LiquidityPanel symbol={symbol} interval={interval_} />
      <VolatilityConePanel symbol={symbol} interval={interval_} />
      <ChartTypesPanel symbol={symbol} interval={interval_} />
      <CascadesPanel symbol={symbol} interval={interval_} />
      <KalmanPanel symbol={symbol} interval={interval_} />
      <GarchPanel symbol={symbol} interval={interval_} />
      <VpinPanel symbol={symbol} interval={interval_} />
      <KyleLambdaPanel symbol={symbol} interval={interval_} />
      <HalfLifePanel symbol={symbol} interval={interval_} />
      <EntropyPanel symbol={symbol} interval={interval_} />
      <MarkovRegimePanel symbol={symbol} interval={interval_} />
      <CointegrationPanel symbol={symbol} interval={interval_} />
      <LeadLagPanel symbol={symbol} interval={interval_} />
      <BookImbalancePanel symbol={symbol} />
      <MtfAlignmentPanel symbol={symbol} />
      <RegimePanel symbol={symbol} interval={interval_} />
      <FundingPanel symbol={symbol} />
      <NotesPanel
        symbol={symbol}
        interval={interval_}
        notes={chartNotes}
        anchor={
          latestCandle
            ? {
                open_time_ms: latestCandle.open_time_ms,
                price: latestCandle.close,
              }
            : null
        }
        onChanged={loadNotes}
      />
      <JournalInsightsPanel version={notesVersion} />

      <div className="rounded-lg border border-gray-800 bg-gray-900 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-medium text-gray-300">
            Spread — {symbol}
            {quoteSymbol ? ` / ${quoteSymbol}` : ""} ({interval_})
          </h3>
          <div className="flex items-center gap-2">
            <button
              type="button"
              className={descriptionButtonClass}
              onClick={() => setActiveDescription({ title: "Spread chart", text: CHART_DESCRIPTIONS.spread })}
            >
              Description
            </button>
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
          <div className="mb-3 flex items-center justify-between gap-3">
            <h3 className="text-sm font-medium text-gray-300">
              {pane.label} — {symbol} ({interval_})
            </h3>
            <button
              type="button"
              className={descriptionButtonClass}
              onClick={() => setActiveDescription({ title: `${pane.label} chart`, text: PANE_DESCRIPTIONS[pane.id] })}
            >
              Description
            </button>
          </div>
          {loadingIndicators ? (
            <div className="flex h-44 items-center justify-center text-gray-500">
              Loading...
            </div>
          ) : (
            <IndicatorChart series={pane.series} />
          )}
        </div>
      ))}
      {activeDescription && (
        <ChartDescription
          title={activeDescription.title}
          description={activeDescription.text}
          onClose={() => setActiveDescription(null)}
        />
      )}
      {analysisOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onMouseDown={(event) => { if (event.target === event.currentTarget) setAnalysisOpen(false); }}>
          <section role="dialog" aria-modal="true" aria-labelledby="chart-analysis-title" className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-gray-700 bg-gray-900 p-5 shadow-2xl">
            <div className="flex items-center justify-between gap-4">
              <div>
                <h2 id="chart-analysis-title" className="text-base font-semibold text-gray-100">{analysisMode === "history" ? "Analysis history" : "AI chart analysis"}</h2>
                <p className="mt-1 text-xs text-gray-400">{symbol} · {interval_} · Candlestick chart</p>
              </div>
              <button type="button" aria-label="Close analysis" onClick={() => setAnalysisOpen(false)} className="rounded px-2 py-1 text-lg leading-none text-gray-400 hover:bg-gray-800 hover:text-white">×</button>
            </div>
            {analysisLoading ? <p className="py-8 text-sm text-gray-400">{analysisMode === "history" ? "Loading history…" : "Analyzing chart data…"}</p> : null}
            {analysisError && <p role="alert" className="mt-4 rounded border border-red-800 bg-red-950/40 p-3 text-sm text-red-300">{analysisError}</p>}
            {!analysisLoading && !analysisError && analysisMode === "answer" && analysis && <article className="mt-4 whitespace-pre-wrap text-sm leading-6 text-gray-200">{analysis.response}</article>}
            {!analysisLoading && !analysisError && analysisMode === "history" && (analysisHistory.length ? <ul className="mt-4 space-y-3">{analysisHistory.map((item) => <li key={item.id} className="rounded-lg border border-gray-800 p-3"><time className="text-xs text-gray-500">{new Date(item.created_at).toLocaleString()}</time><p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-gray-200">{item.response}</p></li>)}</ul> : <p className="py-8 text-sm text-gray-400">No saved analyses for {symbol} ({interval_}) yet.</p>)}
          </section>
        </div>
      )}
    </div>
  );
}
