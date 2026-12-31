import { clearSession, loadSession, saveSession } from '../auth/storage';
import { oidcConfigFromEnv, refreshToken } from '../auth/oidc';
import { readSse } from '../lib/sse';
import type {
  AlertCoverageResponse,
  AlertRule,
  AlertInsights,
  AlertPreview,
  AnchoredVwapSeries,
  AlertTemplate,
  AlertTrigger,
  Anomaly,
  AnomalyParams,
  AssetSearchCoin,
  BackfillJob,
  BacktestRun,
  BookImbalanceReport,
  Candle,
  CascadesReport,
  ChartAnalysis,
  ChartNote,
  ChartTypesReport,
  ChartWorkspace,
  DashboardLayout,
  CopilotConversation,
  CopilotDraft,
  CopilotDraftResolution,
  CopilotMessage,
  CopilotReply,
  CopilotStreamEvent,
  CointegrationReport,
  CorrelationSnapshot,
  DataQualityReport,
  DeliveryAttempt,
  DepthBook,
  DerivativeSample,
  FundingCarryResponse,
  DivergenceRadarReport,
  EntropyReport,
  FibonacciReport,
  GarchReport,
  HalfLifeReport,
  HurstReport,
  IndicatorPoint,
  IndicatorSeries,
  JournalInsights,
  KalmanReport,
  KyleLambdaReport,
  LargePrint,
  LeadLagReport,
  LevelsSnapshot,
  LiquidationHeatmap,
  LiquidationTape,
  LiquidityReport,
  MarketPairCoin,
  MarkovRegimeReport,
  MarketDigest,
  MarketDigestDetail,
  MarketDigestSettings,
  MomentumRotationResponse,
  MarketBreadth,
  PositionSizingRequest,
  PositionSizingResponse,
  MonteCarloReport,
  MtfAlignmentReport,
  NotificationChannel,
  NotificationChannelKind,
  NotificationDelivery,
  OptimizationGrid,
  OptimizationRun,
  NotificationDigest,
  NotificationSettings,
  OrderFlow,
  PaperAnalytics,
  ExecutionQuality,
  PaperFillMarker,
  PaperPortfolio,
  PatternReport,
  PatternStatsReport,
  Portfolio,
  PortfolioDetail,
  PortfolioPosition,
  PortfolioRisk,
  PortfolioSnapshot,
  PortfolioStress,
  TriggerMarkerReport,
  TriggerSummary,
  TriggerStats,
  PortfolioSide,
  PortfolioValuation,
  PriceActionReport,
  PublicShare,
  RegimeReport,
  RiskReport,
  ReplaySession,
  ReplayTriggers,
  RuleExpression,
  SeasonalityReport,
  ScreenerScreen,
  ScreenerSnapshot,
  LeaderboardResult,
  SessionsReport,
  ShareLink,
  SmcReport,
  Strategy,
  StrategyBacktest,
  StrategyComparison,
  StrategyOptimizationRun,
  SymbolSummary,
  VolatilityConeReport,
  VolumeProfile,
  VpinReport,
  Watchlist,
} from '../types';

const GATEWAY = '/api';

function expireAuth(): void {
  clearSession();
  window.dispatchEvent(new Event('cryptoscope:auth-expired'));
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  const headers = new Headers({ 'Content-Type': 'application/json' });
  new Headers(init?.headers).forEach((value, key) => headers.set(key, value));
  const session = loadSession();
  if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
  if (method !== 'GET' && !headers.has('Idempotency-Key')) {
    headers.set('Idempotency-Key', crypto.randomUUID());
  }

  const request = () => fetch(`${GATEWAY}${path}`, { ...init, method, headers });
  let response = await request();
  if (response.status === 401) {
    if (!session?.refreshToken) {
      expireAuth();
    } else {
      try {
        const refreshed = await refreshToken(oidcConfigFromEnv(), session.refreshToken);
        const next = {
          ...session,
          accessToken: refreshed.access_token,
          refreshToken: refreshed.refresh_token ?? session.refreshToken,
          expiresAt: Date.now() + refreshed.expires_in * 1000,
          idToken: refreshed.id_token ?? session.idToken,
        };
        saveSession(next);
        headers.set('Authorization', `Bearer ${next.accessToken}`);
        response = await request();
        if (response.status === 401) expireAuth();
      } catch {
        expireAuth();
      }
    }
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({ error: response.statusText }));
    throw new Error(body.error || body.detail || `HTTP ${response.status}`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

async function apiBlob(path: string): Promise<Blob> {
  const headers = new Headers();
  const session = loadSession();
  if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
  const response = await fetch(`${GATEWAY}${path}`, { headers });
  if (!response.ok) {
    throw new Error((await response.text()) || `HTTP ${response.status}`);
  }
  return response.blob();
}

function alertApi<T>(path: string, init?: RequestInit): Promise<T> {
  return api(path, init);
}

function anomalyQuery(params: AnomalyParams): string {
  const p = new URLSearchParams();
  if (params.interval) p.set('interval', params.interval);
  if (params.days) p.set('days', String(params.days));
  if (params.sigma !== undefined) p.set('sigma', String(params.sigma));
  if (params.benchmark) p.set('benchmark', params.benchmark);
  if (params.symbol) p.set('symbol', params.symbol);
  return p.toString();
}

export const client = {
  health(): Promise<{ status: string }> {
    return api('/healthz');
  },

  alertHealth(): Promise<{ status: string }> {
    return api('/healthz/alert-service');
  },

  commandHealth(): Promise<{ status: string }> {
    return api('/healthz/command-service');
  },

  listSymbols(): Promise<{ symbols: string[] }> {
    return api('/v1/symbols');
  },

  searchSymbols(q = '', limit = 50): Promise<{ symbols: SymbolSummary[] }> {
    const p = new URLSearchParams({ q, limit: String(limit) });
    return api(`/v1/symbols/search?${p}`);
  },

  searchAssets(q: string): Promise<{ coins: AssetSearchCoin[] }> {
    const p = new URLSearchParams({ q });
    return api(`/v1/assets/search?${p}`);
  },

  searchAdminMarketPairs(q: string): Promise<{ coins: MarketPairCoin[] }> {
    const p = new URLSearchParams({ q });
    return api(`/v1/admin/market-pairs/search?${p}`);
  },

  listAdminMarketSymbols(): Promise<{ symbols: string[] }> {
    return api('/v1/admin/market-symbols');
  },

  addAdminMarketSymbol(symbol: string): Promise<{ symbol: string; added: boolean }> {
    return api('/v1/admin/market-symbols', {
      method: 'POST',
      body: JSON.stringify({ symbol }),
    });
  },

  getCandles(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
  ): Promise<{ candles: Candle[] }> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    return api(`/v1/candles?${p}`);
  },

  getIndicator(
    symbol: string,
    type: string,
    interval: string,
    period: number,
  ): Promise<{ points: IndicatorPoint[] }> {
    const p = new URLSearchParams({ symbol, type, interval, period: String(period) });
    return api(`/v1/indicators?${p}`);
  },

  getIndicators(
    symbol: string,
    types: string[],
    interval: string,
    period = 14,
  ): Promise<{ series: IndicatorSeries }> {
    const p = new URLSearchParams({
      symbol,
      types: types.join(','),
      interval,
      period: String(period),
    });
    return api(`/v1/indicators/batch?${p}`);
  },

  getLargePrints(
    symbol: string,
    minNotional?: number,
  ): Promise<{ prints: LargePrint[] }> {
    const p = new URLSearchParams({ symbol });
    if (minNotional) p.set('min_notional', String(minNotional));
    return api(`/v1/large-prints?${p}`);
  },

  getDepth(symbol: string, limit?: number): Promise<DepthBook> {
    const p = new URLSearchParams({ symbol });
    if (limit) p.set('limit', String(limit));
    return api(`/v1/depth?${p}`);
  },

  getLiquidations(symbol: string, limit?: number): Promise<LiquidationTape> {
    const p = new URLSearchParams({ symbol });
    if (limit) p.set('limit', String(limit));
    return api(`/v1/liquidations?${p}`);
  },

  getLiquidationHeatmap(symbol: string, limit?: number): Promise<LiquidationHeatmap> {
    const p = new URLSearchParams({ symbol });
    if (limit) p.set('limit', String(limit));
    return api(`/v1/liquidations/heatmap?${p}`);
  },

  getOrderFlow(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
    lookback?: number,
  ): Promise<OrderFlow> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    if (lookback) p.set('lookback', String(lookback));
    return api(`/v1/orderflow?${p}`);
  },

  getVolumeProfile(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
    bins?: number,
  ): Promise<VolumeProfile> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    if (bins) p.set('bins', String(bins));
    return api(`/v1/volume-profile?${p}`);
  },

  getLevels(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
  ): Promise<LevelsSnapshot> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    return api(`/v1/levels?${p}`);
  },

  getAnchoredVwap(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
    anchorMs?: number,
    bands?: number,
  ): Promise<AnchoredVwapSeries> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    if (anchorMs !== undefined) p.set('anchor_ms', String(anchorMs));
    if (bands !== undefined) p.set('bands', String(bands));
    return api(`/v1/anchored-vwap?${p}`);
  },

  getPatterns(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
  ): Promise<PatternReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    return api(`/v1/patterns?${p}`);
  },

  getPatternStats(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
  ): Promise<PatternStatsReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    return api(`/v1/pattern-stats?${p}`);
  },
  getHurst(
    symbol: string,
    interval: string,
    minLag?: number,
    maxLag?: number,
  ): Promise<HurstReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (minLag) p.set('min_lag', String(minLag));
    if (maxLag) p.set('max_lag', String(maxLag));
    return api(`/v1/hurst?${p}`);
  },
  getLiquidity(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
  ): Promise<LiquidityReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    return api(`/v1/liquidity?${p}`);
  },
  getVolatilityCone(
    symbol: string,
    interval: string,
    horizons?: number[],
  ): Promise<VolatilityConeReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (horizons && horizons.length > 0) p.set('horizons', horizons.join(','));
    return api(`/v1/volatility-cone?${p}`);
  },
  getChartTypes(
    symbol: string,
    interval: string,
    kind: "heikin-ashi" | "renko" | "kagi" = "heikin-ashi",
    options: { brickPct?: number; reversalPct?: number } = {},
  ): Promise<ChartTypesReport> {
    const p = new URLSearchParams({ symbol, interval, kind });
    if (options.brickPct) p.set('brick_pct', String(options.brickPct));
    if (options.reversalPct) p.set('reversal_pct', String(options.reversalPct));
    return api(`/v1/chart-types?${p}`);
  },
  getCascades(
    symbol: string,
    interval: string,
    options: {
      wickBodyRatio?: number;
      wickAtr?: number;
      volumeMult?: number;
      followBars?: number;
    } = {},
  ): Promise<CascadesReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (options.wickBodyRatio) p.set('wick_body_ratio', String(options.wickBodyRatio));
    if (options.wickAtr) p.set('wick_atr', String(options.wickAtr));
    if (options.volumeMult) p.set('volume_mult', String(options.volumeMult));
    if (options.followBars) p.set('follow_bars', String(options.followBars));
    return api(`/v1/cascades?${p}`);
  },
  getKalman(
    symbol: string,
    interval: string,
    options: { responsiveness?: number } = {},
  ): Promise<KalmanReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (options.responsiveness) p.set('responsiveness', String(options.responsiveness));
    return api(`/v1/kalman?${p}`);
  },
  getGarch(
    symbol: string,
    interval: string,
    options: { horizon?: number } = {},
  ): Promise<GarchReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (options.horizon) p.set('horizon', String(options.horizon));
    return api(`/v1/garch?${p}`);
  },
  getVpin(
    symbol: string,
    interval: string,
    options: { buckets?: number } = {},
  ): Promise<VpinReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (options.buckets) p.set('buckets', String(options.buckets));
    return api(`/v1/vpin?${p}`);
  },
  getKyleLambda(symbol: string, interval: string): Promise<KyleLambdaReport> {
    const p = new URLSearchParams({ symbol, interval });
    return api(`/v1/kyle-lambda?${p}`);
  },
  getHalfLife(symbol: string, interval: string): Promise<HalfLifeReport> {
    const p = new URLSearchParams({ symbol, interval });
    return api(`/v1/half-life?${p}`);
  },
  getEntropy(symbol: string, interval: string): Promise<EntropyReport> {
    const p = new URLSearchParams({ symbol, interval });
    return api(`/v1/entropy?${p}`);
  },
  getMarkovRegime(symbol: string, interval: string): Promise<MarkovRegimeReport> {
    const p = new URLSearchParams({ symbol, interval });
    return api(`/v1/markov-regime?${p}`);
  },
  getCointegration(
    symbol: string,
    symbolB: string,
    interval: string,
  ): Promise<CointegrationReport> {
    const p = new URLSearchParams({ symbol, symbol_b: symbolB, interval });
    return api(`/v1/cointegration?${p}`);
  },
  getLeadLag(
    symbol: string,
    symbolB: string,
    interval: string,
    options: { maxLag?: number } = {},
  ): Promise<LeadLagReport> {
    const p = new URLSearchParams({ symbol, symbol_b: symbolB, interval });
    if (options.maxLag) p.set('max_lag', String(options.maxLag));
    return api(`/v1/lead-lag?${p}`);
  },
  getBookImbalance(
    symbol: string,
    options: { limit?: number } = {},
  ): Promise<BookImbalanceReport> {
    const p = new URLSearchParams({ symbol });
    if (options.limit) p.set('limit', String(options.limit));
    return api(`/v1/book-imbalance?${p}`);
  },
  getSeasonality(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
  ): Promise<SeasonalityReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    return api(`/v1/seasonality?${p}`);
  },

  getSmc(
    symbol: string,
    interval: string,
    displacementAtr?: number,
  ): Promise<SmcReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (displacementAtr) p.set('displacement_atr', String(displacementAtr));
    return api(`/v1/smc?${p}`);
  },

  getFibonacci(
    symbol: string,
    interval: string,
    lookback?: number,
  ): Promise<FibonacciReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (lookback) p.set('lookback', String(lookback));
    return api(`/v1/fibonacci?${p}`);
  },

  getSessions(symbol: string, interval: string): Promise<SessionsReport> {
    const p = new URLSearchParams({ symbol, interval });
    return api(`/v1/sessions?${p}`);
  },

  getMonteCarlo(
    symbol: string,
    interval: string,
    options: { horizon?: number; paths?: number; seed?: number } = {},
  ): Promise<MonteCarloReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (options.horizon) p.set('horizon', String(options.horizon));
    if (options.paths) p.set('paths', String(options.paths));
    if (options.seed !== undefined) p.set('seed', String(options.seed));
    return api(`/v1/monte-carlo?${p}`);
  },

  getMtfAlignment(
    symbol: string,
    intervals = '5m,1h,1d',
    bars = 200,
  ): Promise<MtfAlignmentReport> {
    const p = new URLSearchParams({ symbol, intervals, bars: String(bars) });
    return api(`/v1/mtf-alignment?${p}`);
  },

  getPriceAction(
    symbol: string,
    interval: string,
    options: {
      fromMs?: number;
      toMs?: number;
      lookback?: number;
      tolerancePct?: number;
      intervals?: string;
      bars?: number;
    } = {},
  ): Promise<PriceActionReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (options.fromMs !== undefined) p.set('from_ms', String(options.fromMs));
    if (options.toMs !== undefined) p.set('to_ms', String(options.toMs));
    if (options.lookback !== undefined) p.set('lookback', String(options.lookback));
    if (options.tolerancePct !== undefined) {
      p.set('tolerance_pct', String(options.tolerancePct));
    }
    if (options.intervals) p.set('intervals', options.intervals);
    if (options.bars !== undefined) p.set('bars', String(options.bars));
    return api(`/v1/price-action?${p}`);
  },

  getJournalInsights(): Promise<JournalInsights> {
    return api('/v1/journal-insights');
  },

  getDataQuality(
    interval: string,
    symbol?: string,
    minCoveragePct?: number,
  ): Promise<DataQualityReport> {
    const p = new URLSearchParams({ interval });
    if (symbol) p.set('symbol', symbol);
    if (minCoveragePct) p.set('min_coverage_pct', String(minCoveragePct));
    return api(`/v1/data-quality?${p}`);
  },

  getDivergences(interval: string, days = 7): Promise<DivergenceRadarReport> {
    const p = new URLSearchParams({ interval, days: String(days) });
    return api(`/v1/divergences?${p}`);
  },

  getRegime(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
    window?: number,
    efficiency?: number,
  ): Promise<RegimeReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    if (window) p.set('window', String(window));
    if (efficiency) p.set('efficiency', String(efficiency));
    return api(`/v1/regime?${p}`);
  },

  getRisk(
    symbol: string,
    interval: string,
    fromMs?: number,
    toMs?: number,
  ): Promise<RiskReport> {
    const p = new URLSearchParams({ symbol, interval });
    if (fromMs) p.set('from_ms', String(fromMs));
    if (toMs) p.set('to_ms', String(toMs));
    return api(`/v1/risk?${p}`);
  },

  createChartNote(input: {
    symbol: string;
    interval: string;
    open_time_ms: number;
    price: number;
    note: string;
    tag?: string;
  }): Promise<{ id: string }> {
    return api('/v1/chart-notes', { method: 'POST', body: JSON.stringify(input) });
  },

  listChartNotes(symbol?: string, interval?: string, tag?: string): Promise<ChartNote[]> {
    const p = new URLSearchParams();
    if (symbol) p.set('symbol', symbol);
    if (interval) p.set('interval', interval);
    if (tag) p.set('tag', tag);
    const query = p.toString();
    return api(`/v1/chart-notes${query ? `?${query}` : ''}`);
  },

  exportChartNotes(format: 'csv' | 'json', symbol?: string, interval?: string, tag?: string): Promise<Blob> {
    const p = new URLSearchParams({ format });
    if (symbol) p.set('symbol', symbol);
    if (interval) p.set('interval', interval);
    if (tag) p.set('tag', tag);
    return apiBlob(`/v1/chart-notes/export?${p}`);
  },

  updateChartNote(id: string, input: { note: string; tag?: string }): Promise<ChartNote> {
    return api(`/v1/chart-notes/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(input),
    });
  },

  deleteChartNote(id: string): Promise<void> {
    return api(`/v1/chart-notes/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  createStrategy(input: {
    name: string;
    symbol: string;
    interval: string;
    entry_expression: RuleExpression;
    exit_expression: RuleExpression;
    position_size: number;
  }): Promise<{ id: string }> {
    return api('/v1/strategies', { method: 'POST', body: JSON.stringify(input) });
  },

  listStrategies(): Promise<Strategy[]> {
    return api('/v1/strategies');
  },

  deleteStrategy(id: string): Promise<void> {
    return api(`/v1/strategies/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  createPaperPortfolio(
    strategyId: string,
    initialEquity = 10_000,
    options: {
      stopLossPct?: number;
      takeProfitPct?: number;
      trailingStopPct?: number;
      feeBps?: number;
      slippageBps?: number;
    } = {},
  ): Promise<{ id: string }> {
    return api('/v1/paper-portfolios', {
      method: 'POST',
      body: JSON.stringify({
        strategy_id: strategyId,
        initial_equity: initialEquity,
        ...(options.stopLossPct
          ? { stop_loss_pct: options.stopLossPct }
          : {}),
        ...(options.takeProfitPct
          ? { take_profit_pct: options.takeProfitPct }
          : {}),
        ...(options.trailingStopPct
          ? { trailing_stop_pct: options.trailingStopPct }
          : {}),
        ...(options.feeBps ? { fee_bps: options.feeBps } : {}),
        ...(options.slippageBps ? { slippage_bps: options.slippageBps } : {}),
      }),
    });
  },

  listPaperPortfolios(): Promise<PaperPortfolio[]> {
    return api('/v1/paper-portfolios');
  },

  createScreenerScreen(
    name: string,
    filters: Record<string, unknown>,
  ): Promise<{ id: string }> {
    return api('/v1/screener-screens', {
      method: 'POST',
      body: JSON.stringify({ name, filters }),
    });
  },

  listScreenerScreens(): Promise<ScreenerScreen[]> {
    return api('/v1/screener-screens');
  },

  deleteScreenerScreen(id: string): Promise<void> {
    return api(`/v1/screener-screens/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });
  },

  duplicateScreenerScreen(id: string): Promise<{ id: string }> {
    return api(`/v1/screener-screens/${encodeURIComponent(id)}/duplicate`, {
      method: 'POST',
    });
  },

  renameScreenerScreen(id: string, name: string): Promise<ScreenerScreen> {
    return api(`/v1/screener-screens/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    });
  },

  createStrategyOptimization(
    strategyId: string,
    body: {
      days: number;
      train_fraction: number;
      grid: { entry_thresholds: number[]; exit_thresholds: number[] };
    },
  ): Promise<StrategyOptimizationRun> {
    return alertApi(
      `/v1/strategies/${encodeURIComponent(strategyId)}/optimizations`,
      { method: 'POST', body: JSON.stringify(body) },
    );
  },

  getStrategyOptimization(id: string): Promise<StrategyOptimizationRun> {
    return alertApi(`/v1/strategy-optimizations/${encodeURIComponent(id)}`);
  },

  cancelStrategyOptimization(id: string): Promise<StrategyOptimizationRun> {
    return alertApi(
      `/v1/strategy-optimizations/${encodeURIComponent(id)}/cancel`,
      { method: 'POST' },
    );
  },

  deleteStrategyOptimization(id: string): Promise<{ deleted: boolean }> {
    return alertApi(`/v1/strategy-optimizations/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });
  },
  getPaperPortfolio(id: string): Promise<PaperPortfolio> {
    return api(`/v1/paper-portfolios/${encodeURIComponent(id)}`);
  },

  getPaperAnalytics(id: string): Promise<PaperAnalytics> {
    return api(`/v1/paper-portfolios/${encodeURIComponent(id)}/analytics`);
  },

  getExecutionQuality(id: string): Promise<ExecutionQuality> {
    return api(`/v1/paper-portfolios/${encodeURIComponent(id)}/execution-quality`);
  },

  exportPaperAnalytics(id: string, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/paper-portfolios/${encodeURIComponent(id)}/analytics/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  exportPaperPortfolio(id: string, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/paper-portfolios/${encodeURIComponent(id)}/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  exportPaperPortfolioFills(id: string, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/paper-portfolios/${encodeURIComponent(id)}/fills/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  getPaperFills(symbol: string, limit = 200): Promise<PaperFillMarker[]> {
    const p = new URLSearchParams({ symbol, limit: String(limit) });
    return api(`/v1/paper-fills?${p}`);
  },

  comparePaperPortfolios(ids: string[]): Promise<PaperAnalytics[]> {
    const p = new URLSearchParams({ ids: ids.join(',') });
    return api(`/v1/paper-portfolios/comparison?${p}`);
  },

  stopPaperPortfolio(id: string): Promise<PaperPortfolio> {
    return api(`/v1/paper-portfolios/${encodeURIComponent(id)}/stop`, {
      method: 'POST',
    });
  },

  resetPaperPortfolio(id: string): Promise<PaperPortfolio> {
    return api(`/v1/paper-portfolios/${encodeURIComponent(id)}/reset`, {
      method: 'POST',
    });
  },

  duplicatePaperPortfolio(id: string): Promise<{ id: string }> {
    return api(`/v1/paper-portfolios/${encodeURIComponent(id)}/duplicate`, {
      method: 'POST',
    });
  },

  deletePaperPortfolio(id: string): Promise<void> {
    return api(`/v1/paper-portfolios/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });
  },

  renamePaperPortfolio(id: string, name: string): Promise<PaperPortfolio> {
    return api(`/v1/paper-portfolios/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    });
  },

  createReplaySession(input: {
    symbol: string;
    interval: string;
    initial_equity?: number;
    feeBps?: number;
    slippageBps?: number;
  }): Promise<{ id: string }> {
    return api('/v1/replay-sessions', {
      method: 'POST',
      body: JSON.stringify({
        symbol: input.symbol,
        interval: input.interval,
        initial_equity: input.initial_equity,
        ...(input.feeBps ? { fee_bps: input.feeBps } : {}),
        ...(input.slippageBps ? { slippage_bps: input.slippageBps } : {}),
      }),
    });
  },

  getReplaySession(id: string): Promise<ReplaySession> {
    return api(`/v1/replay-sessions/${encodeURIComponent(id)}`);
  },

  placeReplayOrder(
    id: string,
    input: { side: 'buy' | 'sell'; price: number; time_ms: number; size?: number },
  ): Promise<ReplaySession> {
    return api(`/v1/replay-sessions/${encodeURIComponent(id)}/orders`, {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  closeReplaySession(
    id: string,
    input: { price: number; time_ms: number },
  ): Promise<ReplaySession> {
    return api(`/v1/replay-sessions/${encodeURIComponent(id)}/close`, {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  deleteReplaySession(id: string): Promise<void> {
    return api(`/v1/replay-sessions/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });
  },

  runStrategyBacktest(input: {
    symbol: string;
    interval: string;
    days: number;
    entry_expression: RuleExpression;
    exit_expression: RuleExpression;
    position_size: number;
  }): Promise<StrategyBacktest> {
    return api('/v1/strategy-backtests', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  compareStrategies(
    strategyIds: string[],
    days = 7,
  ): Promise<StrategyComparison> {
    return api('/v1/strategy-comparisons', {
      method: 'POST',
      body: JSON.stringify({ strategy_ids: strategyIds, days }),
    });
  },

  createCopilotConversation(title = ''): Promise<{ id: string }> {
    return api('/v1/copilot/conversations', {
      method: 'POST',
      body: JSON.stringify({ title }),
    });
  },

  listCopilotConversations(): Promise<CopilotConversation[]> {
    return api('/v1/copilot/conversations');
  },

  getCopilotUsage(days = 30): Promise<import('../types').CopilotUsage> {
    return api(`/v1/copilot/usage?days=${days}`);
  },

  listCopilotMessages(conversationId: string): Promise<CopilotMessage[]> {
    return api(`/v1/copilot/conversations/${encodeURIComponent(conversationId)}/messages`);
  },

  sendCopilotMessage(conversationId: string, content: string): Promise<CopilotReply> {
    return api(`/v1/copilot/conversations/${encodeURIComponent(conversationId)}/messages`, {
      method: 'POST',
      body: JSON.stringify({ content }),
    });
  },

  /**
   * Send a turn and consume the SSE reply (status, tool, draft, answer, done).
   * Uses fetch rather than EventSource because the gateway wants a bearer
   * token and the request is a POST with a body.
   */
  async sendCopilotMessageStream(
    conversationId: string,
    content: string,
    onEvent: (event: CopilotStreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const headers = new Headers({
      Accept: 'text/event-stream',
      'Content-Type': 'application/json',
    });
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    const response = await fetch(
      `${GATEWAY}/v1/copilot/conversations/${encodeURIComponent(conversationId)}/messages`,
      { method: 'POST', headers, body: JSON.stringify({ content }), signal },
    );
    if (!response.ok || !response.body) {
      throw new Error(`Copilot stream failed: HTTP ${response.status}`);
    }
    await readSse(response.body, (data) => {
      try {
        onEvent(JSON.parse(data) as CopilotStreamEvent);
      } catch {
        // A malformed frame is skipped rather than breaking the stream.
      }
    });
  },

  listCopilotDrafts(conversationId: string): Promise<CopilotDraft[]> {
    return api(
      `/v1/copilot/conversations/${encodeURIComponent(conversationId)}/drafts`,
    );
  },

  confirmCopilotDraft(
    conversationId: string,
    draftId: string,
  ): Promise<CopilotDraftResolution> {
    return api(
      `/v1/copilot/conversations/${encodeURIComponent(conversationId)}/drafts/${encodeURIComponent(draftId)}/confirm`,
      { method: 'POST' },
    );
  },

  cancelCopilotDraft(conversationId: string, draftId: string): Promise<CopilotDraft> {
    return api(
      `/v1/copilot/conversations/${encodeURIComponent(conversationId)}/drafts/${encodeURIComponent(draftId)}/cancel`,
      { method: 'POST' },
    );
  },

  createChartAnalysis(input: {
    chart_id: string;
    symbol: string;
    interval: string;
    candles: Candle[];
    indicators: Record<string, IndicatorPoint[]>;
  }): Promise<ChartAnalysis> {
    return api('/v1/chart-analyses', { method: 'POST', body: JSON.stringify(input) });
  },

  listChartAnalyses(chartId: string, symbol: string, interval: string): Promise<ChartAnalysis[]> {
    const p = new URLSearchParams({ chart_id: chartId, symbol, interval });
    return api(`/v1/chart-analyses?${p}`);
  },

  compareSymbols(symbols: string[], interval: string, fromMs: number, toMs: number): Promise<{
    interval: string; from_ms: number; to_ms: number;
    series: { symbol: string; points: { time_ms: number; value: number }[] }[];
  }> {
    const p = new URLSearchParams({ symbols: symbols.join(','), interval, from_ms: String(fromMs), to_ms: String(toMs) });
    return api(`/v1/compare?${p}`);
  },

  exportCompare(symbols: string[], interval: string, fromMs: number, toMs: number, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ symbols: symbols.join(','), interval, from_ms: String(fromMs), to_ms: String(toMs), format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/compare/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  positionSizing(input: PositionSizingRequest): Promise<PositionSizingResponse> {
    return api('/v1/position-sizing', { method: 'POST', body: JSON.stringify(input) });
  },

  simulateDca(input: import('../types').DcaSimulationRequest): Promise<import('../types').DcaSimulation> {
    return api('/v1/dca-simulator', { method: 'POST', body: JSON.stringify(input) });
  },

  getMomentumRotation(interval = '1h', symbols?: string[]): Promise<MomentumRotationResponse> {
    const p = new URLSearchParams({ interval });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return api(`/v1/momentum-rotation?${p}`);
  },

  getBreakouts(interval = '1h', lookback = 20, symbols?: string[]): Promise<import('../types').BreakoutReport> {
    const p = new URLSearchParams({ interval, lookback: String(lookback) });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return api(`/v1/breakouts?${p}`);
  },

  getMarketBreadth(interval = '1h', lookbackDays = 1, symbols?: string[]): Promise<MarketBreadth> {
    const p = new URLSearchParams({ interval, lookback_days: String(lookbackDays) });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return api(`/v1/market-breadth?${p}`);
  },

  exportMarketBreadth(interval = '1h', lookbackDays = 1, format: 'csv' | 'json' = 'csv', symbols?: string[]): Promise<Blob> {
    const p = new URLSearchParams({ interval, lookback_days: String(lookbackDays), format });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return apiBlob(`/v1/market-breadth/export?${p}`);
  },

  getBasis(symbolA: string, symbolB: string, interval: string, fromMs: number, toMs: number): Promise<import('../types').BasisResponse> {
    const p = new URLSearchParams({ symbol_a: symbolA, symbol_b: symbolB, interval, from_ms: String(fromMs), to_ms: String(toMs) });
    return api(`/v1/basis?${p}`);
  },

  getLeaderboard(
    interval = '1h',
    lookbackDays = 1,
    direction: 'gainers' | 'losers' | 'both' = 'both',
    limit = 10,
    symbols?: string[],
  ): Promise<LeaderboardResult> {
    const p = new URLSearchParams({
      interval,
      lookback_days: String(lookbackDays),
      direction,
      limit: String(limit),
    });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return api(`/v1/leaderboard?${p}`);
  },

  getTicker(
    interval = '1m',
    windowHours = 24,
    limit = 50,
    symbols?: string[],
  ): Promise<import('../types').TickerResult> {
    const p = new URLSearchParams({
      interval,
      window_hours: String(windowHours),
      limit: String(limit),
    });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return api(`/v1/ticker?${p}`);
  },

  getVolumeLeaders(
    interval = '1h',
    lookbackDays = 1,
    limit = 10,
    symbols?: string[],
  ): Promise<import('../types').VolumeLeadersResult> {
    const p = new URLSearchParams({
      interval,
      lookback_days: String(lookbackDays),
      limit: String(limit),
    });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return api(`/v1/volume-leaders?${p}`);
  },

  getSentiment(
    interval = '1h',
    lookbackDays = 7,
    historyBars = 24,
    symbols?: string[],
  ): Promise<import('../types').SentimentReport> {
    const p = new URLSearchParams({
      interval,
      lookback_days: String(lookbackDays),
      history_bars: String(historyBars),
    });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return api(`/v1/sentiment?${p}`);
  },

  getScreener(
    interval = '1h',
    days = 7,
    sigma = 2,
    symbols?: string[],
  ): Promise<ScreenerSnapshot> {
    const p = new URLSearchParams({
      interval,
      days: String(days),
      sigma: String(sigma),
    });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    return api(`/v1/screener?${p}`);
  },

  exportScreener(
    interval: string,
    days: number,
    sigma: number,
    format: 'csv' | 'json',
    symbols?: string[],
  ): Promise<Blob> {
    const p = new URLSearchParams({ interval, days: String(days), sigma: String(sigma), format });
    if (symbols && symbols.length > 0) p.set('symbols', symbols.join(','));
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/screener/export?${p}`, { headers }).then((res) => {
      if (!res.ok) throw new Error(`Export failed: ${res.status}`);
      return res.blob();
    });
  },

  getCorrelation(
    interval = '1h',
    days = 7,
    benchmark = 'BTCUSDT',
    minBars = 20,
  ): Promise<CorrelationSnapshot> {
    const p = new URLSearchParams({
      interval,
      days: String(days),
      benchmark,
      min_bars: String(minBars),
    });
    return api(`/v1/correlation?${p}`);
  },

  exportCorrelation(
    interval: string,
    days: number,
    benchmark: string,
    minBars: number,
    format: 'csv' | 'json',
  ): Promise<Blob> {
    const p = new URLSearchParams({ interval, days: String(days), benchmark, min_bars: String(minBars), format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/correlation/export?${p}`, { headers }).then((res) => {
      if (!res.ok) throw new Error(`Export failed: ${res.status}`);
      return res.blob();
    });
  },

  createStreamToken(
    symbols: string[],
    interval: string,
  ): Promise<{ token: string; expires_in: number }> {
    const p = new URLSearchParams({
      symbols: symbols.join(','),
      interval,
    });
    return api(`/v1/candles/stream-token?${p}`, { method: 'POST' });
  },

  createWatchlist(name: string, symbols: string[]): Promise<{ id: string }> {
    return api('/v1/watchlists', {
      method: 'POST',
      body: JSON.stringify({ name, symbols }),
    });
  },

  importWatchlist(
    content: string,
    name?: string,
    format: 'auto' | 'csv' | 'json' = 'auto',
  ): Promise<{ id: string }> {
    return api('/v1/watchlists/import', {
      method: 'POST',
      body: JSON.stringify({ content, name, format }),
    });
  },

  listWatchlists(): Promise<Watchlist[]> {
    return api('/v1/watchlists');
  },

  getWatchlist(id: string): Promise<Watchlist> {
    return api(`/v1/watchlists/${encodeURIComponent(id)}`);
  },

  updateWatchlist(id: string, name: string, symbols: string[]): Promise<Watchlist> {
    return api(`/v1/watchlists/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify({ name, symbols }),
    });
  },

  renameWatchlist(id: string, name: string): Promise<Watchlist> {
    return api(`/v1/watchlists/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    });
  },

  mergeWatchlistSymbols(id: string, symbols: string[]): Promise<Watchlist> {
    return api(`/v1/watchlists/${encodeURIComponent(id)}/symbols`, {
      method: 'POST',
      body: JSON.stringify({ symbols }),
    });
  },

  removeWatchlistSymbols(id: string, symbols: string[]): Promise<Watchlist> {
    return api(`/v1/watchlists/${encodeURIComponent(id)}/symbols/remove`, {
      method: 'POST',
      body: JSON.stringify({ symbols }),
    });
  },

  deleteWatchlist(id: string): Promise<void> {
    return api(`/v1/watchlists/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  bulkDeleteWatchlists(watchlistIds: string[]): Promise<{ deleted: string[]; skipped: string[] }> {
    return api('/v1/watchlists/bulk-delete', {
      method: 'POST',
      body: JSON.stringify({ watchlist_ids: watchlistIds }),
    });
  },

  exportWatchlist(id: string, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/watchlists/${encodeURIComponent(id)}/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  duplicateWatchlist(id: string): Promise<{ id: string }> {
    return api(`/v1/watchlists/${encodeURIComponent(id)}/duplicate`, { method: 'POST' });
  },

  listChartWorkspaces(): Promise<ChartWorkspace[]> {
    return api('/v1/chart-workspaces');
  },

  createChartWorkspace(input: {
    name: string;
    symbol: string;
    interval: string;
    indicators: string[];
  }): Promise<{ id: string }> {
    return api('/v1/chart-workspaces', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  updateChartWorkspace(
    id: string,
    input: { name: string; symbol: string; interval: string; indicators: string[] },
  ): Promise<ChartWorkspace> {
    return api(`/v1/chart-workspaces/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(input),
    });
  },

  renameChartWorkspace(id: string, name: string): Promise<ChartWorkspace> {
    return api(`/v1/chart-workspaces/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    });
  },

  duplicateChartWorkspace(id: string): Promise<{ id: string }> {
    return api(`/v1/chart-workspaces/${encodeURIComponent(id)}/duplicate`, {
      method: 'POST',
    });
  },

  deleteChartWorkspace(id: string): Promise<void> {
    return api(`/v1/chart-workspaces/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  listDashboardLayouts(): Promise<DashboardLayout[]> {
    return api('/v1/dashboards');
  },

  createDashboardLayout(input: {
    name: string;
    symbol: string;
    interval: string;
    widgets: string[];
  }): Promise<{ id: string }> {
    return api('/v1/dashboards', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  updateDashboardLayout(
    id: string,
    input: { name: string; symbol: string; interval: string; widgets: string[] },
  ): Promise<DashboardLayout> {
    return api(`/v1/dashboards/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(input),
    });
  },

  deleteDashboardLayout(id: string): Promise<void> {
    return api(`/v1/dashboards/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  duplicateDashboardLayout(id: string): Promise<{ id: string }> {
    return api(`/v1/dashboards/${encodeURIComponent(id)}/duplicate`, {
      method: 'POST',
    });
  },

  renameDashboardLayout(id: string, name: string): Promise<DashboardLayout> {
    return api(`/v1/dashboards/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    });
  },

  importAlertRules(rules: unknown[]): Promise<{ created: number; skipped: number; ids: string[] }> {
    return api('/v1/alert-rules/import', {
      method: 'POST',
      body: JSON.stringify({ rules }),
    });
  },

  createAlertRule(input: {
    symbol?: string;
    symbol_b?: string | null;
    comparator?: string;
    threshold?: number;
    interval?: string;
    window_seconds?: number | null;
    cooldown_seconds?: number;
    expression?: RuleExpression | null;
    paper_action?: 'buy' | 'sell' | null;
    paper_portfolio_id?: string | null;
  }): Promise<{ id: string }> {
    return api('/v1/alert-rules', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  previewAlertRule(input: {
    symbol?: string;
    symbol_b?: string | null;
    comparator?: string;
    threshold?: number;
    interval?: string;
    window_seconds?: number | null;
    cooldown_seconds?: number;
    expression?: RuleExpression | null;
    bars?: number;
  }): Promise<AlertPreview> {
    return alertApi('/v1/alert-rules/preview', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  listNotificationChannels(): Promise<NotificationChannel[]> {
    return alertApi('/v1/notification-channels');
  },

  createNotificationChannel(input: {
    name: string;
    kind: NotificationChannelKind;
    config: Record<string, unknown>;
    secret?: string | null;
    enabled?: boolean;
  }): Promise<NotificationChannel> {
    return alertApi('/v1/notification-channels', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  updateNotificationChannel(
    channelId: string,
    input: {
      name?: string;
      config?: Record<string, unknown>;
      secret?: string | null;
      clear_secret?: boolean;
      enabled?: boolean;
    },
  ): Promise<NotificationChannel> {
    return alertApi(`/v1/notification-channels/${encodeURIComponent(channelId)}`, {
      method: 'PATCH',
      body: JSON.stringify(input),
    });
  },

  deleteNotificationChannel(channelId: string): Promise<void> {
    return alertApi(`/v1/notification-channels/${encodeURIComponent(channelId)}`, {
      method: 'DELETE',
    });
  },

  getNotificationSettings(): Promise<NotificationSettings> {
    return alertApi('/v1/notification-settings');
  },

  saveNotificationSettings(input: Omit<NotificationSettings, 'tenant_id'>): Promise<NotificationSettings> {
    return alertApi('/v1/notification-settings', {
      method: 'PUT',
      body: JSON.stringify(input),
    });
  },

  getRuleChannels(ruleId: string): Promise<{ rule_id: string; channel_ids: string[] }> {
    return alertApi(`/v1/alert-rules/${encodeURIComponent(ruleId)}/channels`);
  },

  setRuleChannels(ruleId: string, channelIds: string[]): Promise<{ rule_id: string; channel_ids: string[] }> {
    return alertApi(`/v1/alert-rules/${encodeURIComponent(ruleId)}/channels`, {
      method: 'PUT',
      body: JSON.stringify({ channel_ids: channelIds }),
    });
  },

  listNotificationDeliveries(limit = 50): Promise<NotificationDelivery[]> {
    return alertApi(`/v1/notification-deliveries?limit=${limit}`);
  },

  listDeliveryAttempts(limit = 50): Promise<DeliveryAttempt[]> {
    return alertApi(`/v1/notification-attempts?limit=${limit}`);
  },

  listNotificationDigests(limit = 30): Promise<NotificationDigest[]> {
    return alertApi(`/v1/notification-digests?limit=${limit}`);
  },

  listAlertTemplates(): Promise<AlertTemplate[]> {
    return api('/v1/alert-templates');
  },

  listAlertRules(tenantId?: string): Promise<AlertRule[]> {
    const p = tenantId ? `?tenant_id=${encodeURIComponent(tenantId)}` : '';
    return alertApi(`/v1/alert-rules${p}`);
  },

  exportAlertRules(format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/alert-rules/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  getAlertRule(ruleId: string): Promise<AlertRule> {
    return alertApi(`/v1/alert-rules/${encodeURIComponent(ruleId)}`);
  },

  deleteAlertRule(ruleId: string): Promise<void> {
    return alertApi(`/v1/alert-rules/${encodeURIComponent(ruleId)}`, { method: 'DELETE' });
  },

  updateAlertRuleStatus(
    ruleId: string,
    status: 'active' | 'paused',
    snoozeSeconds?: number,
  ): Promise<{ id: string; status: string; snoozed_until?: string | null }> {
    return api(`/v1/alert-rules/${encodeURIComponent(ruleId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ status, ...(snoozeSeconds ? { snooze_seconds: snoozeSeconds } : {}) }),
    });
  },

  duplicateAlertRule(ruleId: string): Promise<{ id: string }> {
    return api(`/v1/alert-rules/${encodeURIComponent(ruleId)}/duplicate`, { method: 'POST' });
  },

  bulkUpdateAlertRuleStatus(ruleIds: string[], status: 'active' | 'paused'): Promise<{ updated: string[]; skipped: string[] }> {
    return api('/v1/alert-rules/bulk-status', {
      method: 'POST',
      body: JSON.stringify({ rule_ids: ruleIds, status }),
    });
  },

  bulkSnoozeAlertRules(ruleIds: string[], snoozeSeconds: number): Promise<{ updated: string[]; skipped: string[] }> {
    return api('/v1/alert-rules/bulk-snooze', {
      method: 'POST',
      body: JSON.stringify({ rule_ids: ruleIds, snooze_seconds: snoozeSeconds }),
    });
  },

  bulkDeleteAlertRules(ruleIds: string[]): Promise<{ deleted: string[]; skipped: string[] }> {
    return api('/v1/alert-rules/bulk-delete', {
      method: 'POST',
      body: JSON.stringify({ rule_ids: ruleIds }),
    });
  },

  createBacktestRun(ruleId: string, days: number): Promise<BacktestRun> {
    return alertApi(`/v1/alert-rules/${encodeURIComponent(ruleId)}/backtests`, {
      method: 'POST',
      body: JSON.stringify({ days }),
    });
  },

  getReplayTriggers(
    ruleId: string,
    fromMs: number,
    toMs: number,
  ): Promise<ReplayTriggers> {
    return alertApi(`/v1/alert-rules/${encodeURIComponent(ruleId)}/replay-triggers`, {
      method: 'POST',
      body: JSON.stringify({ from_ms: fromMs, to_ms: toMs }),
    });
  },

  listBacktestRuns(ruleId?: string, limit = 20): Promise<BacktestRun[]> {
    const p = new URLSearchParams({ limit: String(limit) });
    if (ruleId) p.set('rule_id', ruleId);
    return alertApi(`/v1/backtests?${p}`);
  },

  getBacktestRun(runId: string): Promise<BacktestRun> {
    return alertApi(`/v1/backtests/${encodeURIComponent(runId)}`);
  },

  exportBacktestRun(id: string, format: 'csv' | 'json' = 'csv'): Promise<Blob> {
    return apiBlob(`/v1/backtests/${encodeURIComponent(id)}/export?format=${format}`);
  },

  cancelBacktestRun(runId: string): Promise<BacktestRun> {
    return alertApi(`/v1/backtests/${encodeURIComponent(runId)}/cancel`, {
      method: 'POST',
    });
  },

  retryBacktestRun(runId: string): Promise<BacktestRun> {
    return alertApi(`/v1/backtests/${encodeURIComponent(runId)}/retry`, {
      method: 'POST',
    });
  },

  deleteBacktestRun(runId: string): Promise<{ deleted: boolean }> {
    return alertApi(`/v1/backtests/${encodeURIComponent(runId)}`, {
      method: 'DELETE',
    });
  },

  createOptimizationRun(
    ruleId: string,
    payload: { days: number; train_fraction: number; grid: OptimizationGrid },
  ): Promise<OptimizationRun> {
    return alertApi(`/v1/alert-rules/${encodeURIComponent(ruleId)}/optimizations`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  getOptimizationRun(runId: string): Promise<OptimizationRun> {
    return alertApi(`/v1/optimizations/${encodeURIComponent(runId)}`);
  },

  cancelOptimizationRun(runId: string): Promise<OptimizationRun> {
    return alertApi(`/v1/optimizations/${encodeURIComponent(runId)}/cancel`, {
      method: 'POST',
    });
  },

  retryOptimizationRun(runId: string): Promise<OptimizationRun> {
    return alertApi(`/v1/optimizations/${encodeURIComponent(runId)}/retry`, {
      method: 'POST',
    });
  },

  deleteOptimizationRun(runId: string): Promise<{ deleted: boolean }> {
    return alertApi(`/v1/optimizations/${encodeURIComponent(runId)}`, {
      method: 'DELETE',
    });
  },

  listTriggers(tenantId?: string, limit = 50): Promise<AlertTrigger[]> {
    const p = new URLSearchParams({ limit: String(limit) });
    if (tenantId) p.set('tenant_id', tenantId);
    return alertApi(`/v1/triggers?${p}`);
  },

  listTriggerMarkers(
    symbol: string,
    options: { from_ms?: number; to_ms?: number; limit?: number } = {},
  ): Promise<TriggerMarkerReport> {
    const p = new URLSearchParams({ symbol });
    if (options.from_ms !== undefined) p.set('from_ms', String(options.from_ms));
    if (options.to_ms !== undefined) p.set('to_ms', String(options.to_ms));
    if (options.limit !== undefined) p.set('limit', String(options.limit));
    return api(`/v1/trigger-markers?${p}`);
  },

  exportTriggers(format: 'csv' | 'json', limit = 1000): Promise<Blob> {
    const p = new URLSearchParams({ format, limit: String(limit) });
    return apiBlob(`/v1/triggers/export?${p}`);
  },

  clearTriggers(acknowledgedOnly: boolean): Promise<{ deleted: number }> {
    return alertApi(`/v1/triggers?acknowledged_only=${acknowledgedOnly}`, { method: 'DELETE' });
  },

  ackTrigger(triggerId: string): Promise<AlertTrigger> {
    return alertApi(`/v1/triggers/${encodeURIComponent(triggerId)}/ack`, { method: 'POST' });
  },

  ackAllTriggers(filters?: { rule_id?: string; symbol?: string }): Promise<{ acknowledged: number }> {
    const p = new URLSearchParams();
    if (filters?.rule_id) p.set('rule_id', filters.rule_id);
    if (filters?.symbol) p.set('symbol', filters.symbol);
    const q = p.toString();
    return alertApi(`/v1/triggers/ack-all${q ? `?${q}` : ''}`, { method: 'POST' });
  },

  pruneTriggers(olderThanDays: number): Promise<{ deleted: number }> {
    return alertApi('/v1/triggers/prune', {
      method: 'POST',
      body: JSON.stringify({ older_than_days: olderThanDays }),
    });
  },

  getTriggerSummary(days = 7, symbol?: string): Promise<TriggerSummary> {
    const p = new URLSearchParams({ days: String(days) });
    if (symbol) p.set('symbol', symbol);
    return alertApi(`/v1/triggers/summary?${p}`);
  },

  exportTriggerSummary(format: 'csv' | 'json', days = 7, symbol?: string): Promise<Blob> {
    const p = new URLSearchParams({ format, days: String(days) });
    if (symbol) p.set('symbol', symbol);
    return apiBlob(`/v1/triggers/summary/export?${p}`);
  },

  getTriggerStats(days = 7, symbol?: string): Promise<TriggerStats> {
    const p = new URLSearchParams({ days: String(days) });
    if (symbol) p.set('symbol', symbol);
    return alertApi(`/v1/triggers/stats?${p}`);
  },

  exportTriggerStats(format: 'csv' | 'json', days = 7, symbol?: string): Promise<Blob> {
    const p = new URLSearchParams({ format, days: String(days) });
    if (symbol) p.set('symbol', symbol);
    return apiBlob(`/v1/triggers/stats/export?${p}`);
  },

  getAlertInsights(days = 30): Promise<AlertInsights> {
    return alertApi(`/v1/alert-insights?days=${days}`);
  },

  createBackfillJob(input: {
    symbol: string;
    interval: string;
    days: number;
  }): Promise<BackfillJob> {
    return api('/v1/admin/price-history/backfill', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  listBackfillJobs(limit = 20): Promise<BackfillJob[]> {
    return api(`/v1/admin/price-history/backfill?limit=${limit}`);
  },

  cancelBackfillJob(id: string): Promise<BackfillJob> {
    return api(`/v1/admin/price-history/backfill/${encodeURIComponent(id)}/cancel`, {
      method: 'POST',
    });
  },

  retryBackfillJob(id: string): Promise<BackfillJob> {
    return api(`/v1/admin/price-history/backfill/${encodeURIComponent(id)}/retry`, {
      method: 'POST',
    });
  },

  exportCandles(
    symbol: string,
    interval: string,
    format: 'csv' | 'json',
  ): Promise<Blob> {
    const p = new URLSearchParams({ symbol, interval, format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/candles/export?${p}`, { headers }).then((res) => {
      if (!res.ok) throw new Error(`Export failed: ${res.status}`);
      return res.blob();
    });
  },

  listPortfolios(): Promise<Portfolio[]> {
    return api('/v1/portfolios');
  },

  createPortfolio(name: string): Promise<{ id: string }> {
    return api('/v1/portfolios', {
      method: 'POST',
      body: JSON.stringify({ name }),
    });
  },

  getPortfolio(id: string): Promise<PortfolioDetail> {
    return api(`/v1/portfolios/${encodeURIComponent(id)}`);
  },

  updatePortfolio(id: string, name: string): Promise<Portfolio> {
    return api(`/v1/portfolios/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify({ name }),
    });
  },

  renamePortfolio(id: string, name: string): Promise<Portfolio> {
    return api(`/v1/portfolios/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    });
  },

  duplicatePortfolio(id: string): Promise<{ id: string }> {
    return api(`/v1/portfolios/${encodeURIComponent(id)}/duplicate`, {
      method: 'POST',
    });
  },

  deletePortfolio(id: string): Promise<void> {
    return api(`/v1/portfolios/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  createPortfolioSnapshot(
    portfolioId: string,
    input: { total_market_value: number; total_cost_basis: number; total_unrealized_pnl: number; as_of_ms: number },
  ): Promise<PortfolioSnapshot> {
    return api(`/v1/portfolios/${encodeURIComponent(portfolioId)}/snapshots`, {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  listPortfolioSnapshots(portfolioId: string, limit = 200): Promise<PortfolioSnapshot[]> {
    return api(`/v1/portfolios/${encodeURIComponent(portfolioId)}/snapshots?limit=${limit}`);
  },

  exportPortfolioSnapshots(portfolioId: string, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/portfolios/${encodeURIComponent(portfolioId)}/snapshots/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  deletePortfolioSnapshot(portfolioId: string, snapshotId: string): Promise<void> {
    return api(
      `/v1/portfolios/${encodeURIComponent(portfolioId)}/snapshots/${encodeURIComponent(snapshotId)}`,
      { method: 'DELETE' },
    );
  },

  clearPortfolioSnapshots(portfolioId: string): Promise<void> {
    return api(`/v1/portfolios/${encodeURIComponent(portfolioId)}/snapshots`, { method: 'DELETE' });
  },

  exportPortfolio(portfolioId: string, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/portfolios/${encodeURIComponent(portfolioId)}/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  exportPortfolioPositions(portfolioId: string, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/portfolios/${encodeURIComponent(portfolioId)}/positions/export?${p}`, { headers }).then(async (res) => {
      if (!res.ok) throw new Error(await res.text() || 'export failed');
      return res.blob();
    });
  },

  addPortfolioPosition(
    portfolioId: string,
    input: { symbol: string; side: PortfolioSide; quantity: number; price: number },
  ): Promise<PortfolioPosition> {
    return api(`/v1/portfolios/${encodeURIComponent(portfolioId)}/positions`, {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },

  importPortfolioPositions(
    portfolioId: string,
    positions: Array<{ symbol: string; side: 'long' | 'short'; quantity: number; average_cost: number }>,
  ): Promise<{ created: number; updated: number; positions: PortfolioPosition[] }> {
    return api(`/v1/portfolios/${encodeURIComponent(portfolioId)}/positions/import`, {
      method: 'POST',
      body: JSON.stringify({ positions }),
    });
  },

  clearPortfolioPositions(portfolioId: string): Promise<void> {
    return api(`/v1/portfolios/${encodeURIComponent(portfolioId)}/positions`, {
      method: 'DELETE',
    });
  },

  updatePortfolioPosition(
    portfolioId: string,
    positionId: string,
    input: { quantity: number; average_cost: number },
  ): Promise<PortfolioPosition> {
    return api(
      `/v1/portfolios/${encodeURIComponent(portfolioId)}/positions/${encodeURIComponent(positionId)}`,
      { method: 'PUT', body: JSON.stringify(input) },
    );
  },

  closePortfolioPosition(
    portfolioId: string,
    positionId: string,
    input: { quantity: number; price: number },
  ): Promise<PortfolioPosition> {
    return api(
      `/v1/portfolios/${encodeURIComponent(portfolioId)}/positions/${encodeURIComponent(positionId)}/close`,
      { method: 'POST', body: JSON.stringify(input) },
    );
  },

  valuePortfolio(
    positions: { symbol: string; side: PortfolioSide; quantity: number; average_cost: number }[],
    interval = '1m',
  ): Promise<PortfolioValuation> {
    return api('/v1/portfolio-valuation', {
      method: 'POST',
      body: JSON.stringify({ positions, interval }),
    });
  },

  rebalancePortfolio(
    positions: { symbol: string; side: 'long' | 'short'; quantity: number; price: number }[],
    mode: 'equal_weight' | 'targets' = 'equal_weight',
    targets?: { symbol: string; weight: number }[],
  ): Promise<import('../types').RebalanceResult> {
    return api('/v1/portfolio-rebalance', {
      method: 'POST',
      body: JSON.stringify({ positions, mode, targets }),
    });
  },

  getPortfolioDrift(
    positions: { symbol: string; side: 'long' | 'short'; quantity: number; price: number }[],
    mode: 'equal_weight' | 'targets' = 'equal_weight',
    targets?: { symbol: string; weight: number }[],
  ): Promise<import('../types').PortfolioDriftResult> {
    return api('/v1/portfolio-drift', {
      method: 'POST',
      body: JSON.stringify({ positions, mode, targets }),
    });
  },

  valuePortfolioRisk(
    positions: { symbol: string; side: PortfolioSide; quantity: number; average_cost: number }[],
    options: { benchmark?: string; interval?: string; lookback?: number } = {},
  ): Promise<PortfolioRisk> {
    return api('/v1/portfolio-risk', {
      method: 'POST',
      body: JSON.stringify({
        positions,
        benchmark: options.benchmark,
        interval: options.interval,
        lookback: options.lookback,
      }),
    });
  },

  stressPortfolio(
    positions: { symbol: string; side: PortfolioSide; quantity: number; average_cost: number }[],
    options: {
      benchmark?: string;
      interval?: string;
      benchmark_shock_pct?: number;
      shocks?: Record<string, number>;
    } = {},
  ): Promise<PortfolioStress> {
    return api('/v1/portfolio-stress', {
      method: 'POST',
      body: JSON.stringify({
        positions,
        benchmark: options.benchmark,
        interval: options.interval,
        benchmark_shock_pct: options.benchmark_shock_pct,
        shocks: options.shocks,
      }),
    });
  },

  listAnomalies(params: AnomalyParams = {}): Promise<Anomaly[]> {
    return api(`/v1/anomalies?${anomalyQuery(params)}`);
  },

  listDerivatives(symbol: string, limit = 100): Promise<DerivativeSample[]> {
    const p = new URLSearchParams({ symbol, limit: String(limit) });
    return api(`/v1/derivatives?${p}`);
  },

  getFundingArbitrage(limit = 50): Promise<DerivativeSample[]> {
    return api(`/v1/funding-arbitrage?limit=${limit}`);
  },

  getAlertCoverage(symbols: string[]): Promise<AlertCoverageResponse> {
    return api(`/v1/alert-coverage?symbols=${encodeURIComponent(symbols.join(','))}`);
  },

  getFundingCarry(
    symbol: string,
    hours = 24,
    notional = 10_000,
    position: 'short_perp' | 'long_perp' = 'short_perp',
  ): Promise<FundingCarryResponse> {
    const p = new URLSearchParams({
      symbol,
      hours: String(hours),
      notional: String(notional),
      position,
    });
    return api(`/v1/funding-carry?${p}`);
  },

  exportFundingArbitrage(limit: number, format: 'csv' | 'json'): Promise<Blob> {
    const p = new URLSearchParams({ limit: String(limit), format });
    const headers = new Headers();
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    return fetch(`${GATEWAY}/v1/funding-arbitrage/export?${p}`, { headers }).then((res) => {
      if (!res.ok) throw new Error(`Export failed: ${res.status}`);
      return res.blob();
    });
  },

  createShareLink(input: {
    target_type: string;
    target_id?: string | null;
    title: string;
    snapshot: Record<string, unknown>;
    expires_in_days?: number | null;
  }): Promise<ShareLink> {
    return api('/v1/shares', { method: 'POST', body: JSON.stringify(input) });
  },

  listShareLinks(): Promise<ShareLink[]> {
    return api('/v1/shares');
  },

  revokeShareLink(id: string): Promise<void> {
    return api(`/v1/shares/${encodeURIComponent(id)}`, { method: 'DELETE' });
  },

  publicShare(token: string): Promise<PublicShare> {
    return api(`/v1/public/shares/${encodeURIComponent(token)}`);
  },

  getMarketDigestSettings(): Promise<MarketDigestSettings> {
    return api('/v1/market-digest-settings');
  },

  saveMarketDigestSettings(input: MarketDigestSettings): Promise<MarketDigestSettings> {
    return api('/v1/market-digest-settings', {
      method: 'PUT',
      body: JSON.stringify(input),
    });
  },

  listMarketDigests(): Promise<MarketDigest[]> {
    return api('/v1/market-digests');
  },

  getMarketDigest(id: string): Promise<MarketDigestDetail> {
    return api(`/v1/market-digests/${encodeURIComponent(id)}`);
  },

  /**
   * Live radar feed. Resolves when the stream closes; pass a signal to stop it.
   * Uses fetch rather than EventSource because the gateway wants a bearer
   * token, which EventSource cannot send.
   */
  async streamAnomalies(
    params: AnomalyParams,
    onHit: (hit: Anomaly) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    const headers = new Headers({ Accept: 'text/event-stream' });
    const session = loadSession();
    if (session) headers.set('Authorization', `Bearer ${session.accessToken}`);
    const response = await fetch(
      `${GATEWAY}/v1/anomalies/stream?${anomalyQuery(params)}`,
      { headers, signal },
    );
    if (!response.ok || !response.body) {
      throw new Error(`Radar stream failed: HTTP ${response.status}`);
    }
    await readSse(response.body, (data) => {
      try {
        onHit(JSON.parse(data) as Anomaly);
      } catch {
        // A malformed frame is skipped rather than breaking the stream.
      }
    });
  },
};
