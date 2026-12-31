export interface Candle {
  open_time_ms: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  /** Taker-buy part of volume; zero for candles written before trade ingestion. */
  buy_volume?: number;
}

export interface ChartAnalysis {
  id: string;
  chart_id: string;
  symbol: string;
  interval: string;
  response: string;
  created_at: string;
}

/** One basis-point spread point for a pair of venues. */
export interface SpreadPoint {
  time_ms: number;
  bps: number;
}

/** One exchange trade above the ingest notional threshold. */
export interface LargePrint {
  ts_ms: number;
  price: number;
  size: number;
  /** True when the taker was the buyer. */
  buy: boolean;
  notional: number;
}

/** One price level of an order-book snapshot. */
export interface DepthLevel {
  price: number;
  size: number;
}

/** A complete top-of-book observation; snapshots are points in time. */
export interface DepthSnapshot {
  ts_ms: number;
  source: string;
  bids: DepthLevel[];
  asks: DepthLevel[];
  /** Resting-size imbalance in [-1, 1]; positive means bids dominate. */
  imbalance: number;
}

export interface DepthBook {
  symbol: string;
  snapshots: DepthSnapshot[];
}

/** One forced order from a derivatives venue. */
export interface Liquidation {
  symbol: string;
  ts_ms: number;
  source: string;
  /** The liquidated position: a long was sold out, a short was bought back. */
  side: 'long' | 'short';
  price: number;
  size: number;
}

export interface LiquidationTape {
  symbol: string;
  liquidations: Liquidation[];
}

/** One price band × time slice of forced-order notional. */
export interface LiquidationHeatmapCell {
  price_bucket: number;
  time_bucket: number;
  long_notional: number;
  short_notional: number;
  notional: number;
  count: number;
}

/** Forced orders folded into a price × time grid for the heatmap. */
export interface LiquidationHeatmap {
  symbol: string;
  from_ms: number;
  to_ms: number;
  price_min: number;
  price_max: number;
  price_buckets: number;
  time_buckets: number;
  max_notional: number;
  cells: LiquidationHeatmapCell[];
}

/** One price bucket of a volume profile. */
export interface VolumeProfileBin {
  price_low: number;
  price_high: number;
  volume: number;
  buy_volume: number;
  sell_volume: number;
}

/** A price-volume histogram with its point of control and value area. */
export interface VolumeProfile {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bins: VolumeProfileBin[];
  /** Midpoint of the busiest bin; null when the window traded no volume. */
  poc: number | null;
  value_area_low: number | null;
  value_area_high: number | null;
  total_volume: number;
  buy_volume: number;
  sell_volume: number;
}

/** One clustered support or resistance price. */
export interface PriceLevel {
  price: number;
  kind: 'support' | 'resistance';
  touches: number;
  last_touch_ms: number;
}

export interface LevelsSnapshot {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  close: number;
  pivot_count: number;
  levels: PriceLevel[];
}

/** One bar of the anchored VWAP series. */
export interface AnchoredVwapPoint {
  open_time_ms: number;
  vwap: number;
  /** One entry per band, narrowest first. */
  upper: number[];
  lower: number[];
  cumulative_volume: number;
}

/** Anchored VWAP and its standard-deviation bands for one window. */
export interface AnchoredVwapSeries {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  anchor_ms: number;
  bands: number;
  points: AnchoredVwapPoint[];
}

/** A trade-journal note anchored to one candle of a chart series. */
export interface ChartNote {
  id: string;
  tenant_id: string;
  symbol: string;
  interval: string;
  open_time_ms: number;
  price: number;
  note: string;
  tag: string;
  created_at: string;
  updated_at: string;
}

/** One detected candlestick pattern on one bar. */
export interface CandlePattern {
  open_time_ms: number;
  pattern: string;
  direction: 'bullish' | 'bearish' | 'neutral';
  price: number;
}

/** Candlestick patterns for one candle window. */
export interface PatternReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  patterns: CandlePattern[];
}

/** One pooled hour or weekday seasonality summary. */
export interface SeasonBucket {
  key: number;
  samples: number;
  mean_return_pct: number | null;
  median_return_pct: number | null;
  hit_rate_pct: number | null;
}

/** One weekday-hour intersection of the seasonality grid. */
export interface SeasonCell {
  weekday: number;
  hour: number;
  samples: number;
  mean_return_pct: number | null;
  median_return_pct: number | null;
  hit_rate_pct: number | null;
}

/** The 7x24 return grid plus pooled summaries and the extremes. */
export interface SeasonalityReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  returns: number;
  hours: SeasonBucket[];
  weekdays: SeasonBucket[];
  cells: SeasonCell[];
  best_cell: SeasonCell | null;
  worst_cell: SeasonCell | null;
}

/** One timeframe's trend and momentum reading in the alignment panel. */
export interface MtfIntervalScore {
  interval: string;
  bars: number;
  close: number;
  ema_fast: number;
  ema_slow: number;
  rsi: number;
  atr_pct: number;
  trend: 'up' | 'down' | 'flat';
  momentum: 'bullish' | 'bearish' | 'neutral';
  score: number;
}

/** The duration-weighted consensus of the interval scores. */
export interface MtfConsensus {
  score: number;
  label: 'bullish' | 'bearish' | 'mixed';
  aligned: number;
  total: number;
}

/** Multi-timeframe alignment for one symbol. */
export interface MtfAlignmentReport {
  symbol: string;
  bars: number;
  intervals: MtfIntervalScore[];
  consensus: MtfConsensus;
}

/** One ranked frequency in the journal insights. */
export interface JournalCount {
  key: string;
  count: number;
}

/** Aggregate view of the tenant's trade journal. */
export interface JournalInsights {
  total: number;
  tagged: number;
  untagged: number;
  tags: JournalCount[];
  symbols: JournalCount[];
  hours: number[];
  weekdays: number[];
  avg_note_length: number;
  shortest_note_length: number;
  longest_note_length: number;
  first_anchor_ms: number | null;
  last_anchor_ms: number | null;
}

/** One symbol's candle-grid check. */
export interface DataQualityRow {
  symbol: string;
  bars: number;
  expected_bars: number;
  missing_bars: number;
  gap_count: number;
  max_gap_ms: number;
  duplicates: number;
  off_grid: number;
  zero_volume: number;
  coverage_pct: number;
  stale: boolean;
  stale_after_ms: number;
  status: 'ok' | 'degraded' | 'stale' | 'empty';
}

/** Every audited series plus the summary across them. */
export interface DataQualityReport {
  interval: string;
  from_ms: number;
  to_ms: number;
  step_ms: number;
  symbols: number;
  healthy: number;
  degraded: number;
  stale: number;
  empty: number;
  total_bars: number;
  total_missing: number;
  rows: DataQualityRow[];
  worst: DataQualityRow[];
}

/** The four divergence kinds: direction plus regular (reversal) or hidden (continuation). */
export type DivergenceKind =
  | 'bullish_regular'
  | 'bearish_regular'
  | 'bullish_hidden'
  | 'bearish_hidden';

/** One symbol's newest confirmed divergence. */
export interface DivergenceRow {
  symbol: string;
  kind: DivergenceKind;
  direction: 'bullish' | 'bearish';
  time_ms: number;
  price: number;
  rsi: number;
  price_delta: number;
  rsi_delta: number;
  strength: number;
  bars_ago: number;
}

/** The ranked cross-symbol divergence scan. */
export interface DivergenceRadarReport {
  interval: string;
  from_ms: number;
  to_ms: number;
  scanned: number;
  bullish: number;
  bearish: number;
  rows: DivergenceRow[];
}

/** The regime vocabulary shared by the timeline, distribution, and badge. */
export type RegimeName = 'trend_up' | 'trend_down' | 'range' | 'volatile';

/** One uninterrupted run of a regime. */
export interface RegimeSegment {
  regime: RegimeName;
  start_ms: number;
  end_ms: number;
  bars: number;
  change_pct: number;
}

/** How much of the timeline one regime occupied. */
export interface RegimeCount {
  regime: RegimeName;
  bars: number;
  share_pct: number;
  avg_segment_bars: number;
}

/** Current regime, recent segments, and their distribution. */
export interface RegimeReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  window: number;
  efficiency: number;
  current: RegimeName | null;
  current_segment: RegimeSegment | null;
  segments: RegimeSegment[];
  distribution: RegimeCount[];
}

/** One fall from a peak to a trough, and the bar that recovered it. */
export interface DrawdownEpisode {
  peak_ms: number;
  trough_ms: number;
  drawdown_pct: number;
  recovery_ms: number | null;
}

/** Return, dispersion, tail, and drawdown summary for one window. */
export interface RiskReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  first_close: number | null;
  last_close: number | null;
  total_return_pct: number | null;
  annualized_volatility_pct: number | null;
  sharpe: number | null;
  sortino: number | null;
  max_drawdown_pct: number;
  current_drawdown_pct: number;
  var_95_pct: number | null;
  expected_shortfall_95_pct: number | null;
  win_rate_pct: number | null;
  best_bar_pct: number | null;
  worst_bar_pct: number | null;
  drawdowns: DrawdownEpisode[];
}

/** One rule's share of the trigger history. */
export interface RuleInsight {
  rule_id: string;
  symbol: string;
  triggers: number;
  share_pct: number;
  last_trigger_ms: number;
  /** Median seconds between fires; null with fewer than two fires. */
  median_gap_seconds: number | null;
}

export interface SymbolInsight {
  symbol: string;
  triggers: number;
}

/** Trigger history rolled up over a day window. */
export interface AlertInsights {
  days: number;
  from_ms: number;
  to_ms: number;
  total: number;
  busiest_rule_id: string | null;
  rules: RuleInsight[];
  symbols: SymbolInsight[];
  /** 24 counts indexed by UTC hour. */
  hours: number[];
}

/** A saved Market Data view: symbol, interval, and visible indicator keys. */
export interface ChartWorkspace {
  id: string;
  tenant_id: string;
  name: string;
  symbol: string;
  interval: string;
  indicators: string[];
  created_at: string;
  updated_at: string;
}

/** A saved Dashboard view: symbol, interval, and visible widget keys. */
export interface DashboardLayout {
  id: string;
  tenant_id: string;
  name: string;
  symbol: string;
  interval: string;
  widgets: string[];
  created_at: string;
  updated_at: string;
}

/** One bar of the order-flow view with its taker split and divergence mark. */
export interface OrderFlowRow {
  open_time_ms: number;
  close: number;
  volume: number;
  buy_volume: number;
  sell_volume: number;
  delta: number;
  cumulative_delta: number;
  buy_ratio: number | null;
  divergence: 'bullish' | 'bearish' | null;
}

export interface OrderFlow {
  symbol: string;
  total_delta: number;
  buy_volume: number;
  sell_volume: number;
  bullish_divergences: number;
  bearish_divergences: number;
  rows: OrderFlowRow[];
}

/** A saved entry/exit pair for the strategy lab. */
export interface Strategy {
  id: string;
  name: string;
  symbol: string;
  interval: string;
  entry_expression: RuleExpression;
  exit_expression: RuleExpression;
  position_size: number;
  enabled: boolean;
  created_at: string;
}

/** One ranked strategy in a side-by-side comparison. */
export interface BasisPoint {
  time_ms: number;
  bps: number;
  ratio: number;
  close_a: number;
  close_b: number;
}

export interface BasisSummary {
  current_bps: number | null;
  mean_bps: number | null;
  std_bps: number | null;
  min_bps: number | null;
  max_bps: number | null;
  current_ratio: number | null;
}

export interface BasisResponse {
  symbol_a: string;
  symbol_b: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  points: BasisPoint[];
  summary: BasisSummary;
}

export interface MomentumRow {
  symbol: string;
  return_1h_pct: number | null;
  return_24h_pct: number | null;
  return_7d_pct: number | null;
  score: number | null;
  rank: number | null;
  horizons: string[];
  bars: number;
  latest_close: number;
  latest_time_ms: number;
}

export interface MomentumRotationResponse {
  interval: string;
  from_ms: number;
  to_ms: number;
  rows: MomentumRow[];
}

export interface BreakoutRow {
  symbol: string;
  direction: 'up' | 'down' | 'none';
  close: number;
  level: number | null;
  magnitude_pct: number | null;
  lookback: number;
  bars: number;
  latest_time_ms: number | null;
}

export interface BreakoutReport {
  interval: string;
  lookback: number;
  from_ms: number;
  to_ms: number;
  rows: BreakoutRow[];
}

export interface BreadthMover {
  symbol: string;
  return_pct: number;
  close: number;
  volume: number;
}

export interface MarketBreadth {
  interval: string;
  lookback_days: number;
  from_ms: number;
  to_ms: number;
  symbols_evaluated: number;
  advancers: number;
  decliners: number;
  unchanged: number;
  avg_return_pct: number | null;
  total_volume: number;
  top_gainer: BreadthMover | null;
  top_loser: BreadthMover | null;
}

export interface PositionSizingRequest {
  symbol: string;
  interval?: string;
  equity: number;
  risk_pct?: number;
  atr_period?: number;
  atr_multiple?: number;
  stop_pct?: number;
  max_notional_pct?: number;
  side?: 'long' | 'short';
}

export interface PositionSizingResponse {
  symbol: string;
  interval: string;
  side: string;
  latest_close: number;
  latest_time_ms: number;
  atr: number | null;
  stop_source: string;
  stop_distance: number;
  stop_distance_pct: number;
  stop_price: number;
  equity: number;
  risk_pct: number;
  requested_risk: number;
  risk_amount: number;
  quantity: number;
  notional: number;
  capped: boolean;
  targets: { r_multiple: number; price: number }[];
}

export interface StrategyComparisonRow {
  strategy_id: string;
  name: string;
  symbol: string;
  interval: string;
  total_return_pct: number;
  max_drawdown_pct: number;
  sharpe: number | null;
  trades: number;
  win_rate_pct: number | null;
  final_equity: number;
}

/** Several saved strategies simulated over one window and ranked. */
export interface StrategyComparison {
  days: number;
  from_ms: number;
  to_ms: number;
  rows: StrategyComparisonRow[];
}

/** One open or closed virtual position of a paper portfolio. */
export interface PaperPosition {
  id: string;
  size: number;
  entry_price: number;
  entry_time_ms: number;
  exit_price: number | null;
  exit_time_ms: number | null;
  pnl: number | null;
  status: string;
}

/** One simulated fill recorded by the paper-trading loop. */
export interface PaperFill {
  side: string;
  price: number;
  size: number;
  notional: number;
  reason: string;
  fill_time_ms: number;
  /** Fee paid on the fill's notional; the executed price is already slipped. */
  fee?: number;
  /** Market price the decision used, kept beside the executed one. */
  raw_price?: number | null;
}

/** A virtual portfolio marked to the newest known close. */
export interface PaperPortfolio {
  id: string;
  tenant_id: string;
  strategy_id: string;
  name?: string | null;
  symbol: string;
  interval: string;
  initial_equity: number;
  cash: number;
  position_size: number;
  status: string;
  mark_price: number | null;
  equity: number;
  unrealized_pnl: number;
  realized_pnl: number;
  open_position: PaperPosition | null;
  fills: PaperFill[];
  stop_loss_pct?: number | null;
  take_profit_pct?: number | null;
  trailing_stop_pct?: number | null;
  fee_bps?: number;
  slippage_bps?: number;
}

/** One point of the realized paper equity curve. */
export interface PaperEquityPoint {
  time_ms: number;
  equity: number;
}

/** Trade quality for one paper portfolio. */
export interface PaperAnalytics {
  portfolio_id: string;
  initial_equity: number;
  equity: number;
  realized_pnl: number;
  unrealized_pnl: number;
  total_return_pct: number;
  closed_trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number | null;
  avg_win: number | null;
  avg_loss: number | null;
  profit_factor: number | null;
  expectancy: number | null;
  average_r: number | null;
  max_drawdown_pct: number;
  sharpe: number | null;
  equity_curve: PaperEquityPoint[];
  /** Costs booked on the portfolio's fills, beside the net trade metrics. */
  fees_paid?: number;
  slippage_paid?: number;
  /** Buy-and-hold of the same symbol over the same window, when available. */
  benchmark_return_pct?: number | null;
  alpha_pct?: number | null;
  benchmark_excess_return?: number | null;
  benchmark_curve?: PaperEquityPoint[];
}

export interface ExecutionQuality {
  portfolio_id: string;
  fills: number;
  buy_fills: number;
  sell_fills: number;
  total_notional: number;
  total_fees: number;
  avg_fee_bps: number;
  avg_slippage_bps: number;
  worst_slippage_bps: number;
  total_cost_drag: number;
  cost_drag_bps: number;
  grade: string;
}

/** One open or closed long position inside a replay practice session. */
export interface ReplayPosition {
  id: string;
  session_id: string;
  symbol: string;
  size: number;
  entry_price: number;
  entry_time_ms: number;
  exit_price: number | null;
  exit_time_ms: number | null;
  pnl: number | null;
  status: string;
}

/** One manual fill recorded at a replay clock price. */
export interface ReplayFill {
  side: string;
  price: number;
  size: number;
  notional: number;
  reason: string;
  fill_time_ms: number;
  fee?: number;
  raw_price?: number | null;
}

/** A discretionary practice-trading account driven by the replay clock. */
export interface ReplaySession {
  id: string;
  tenant_id: string;
  symbol: string;
  interval: string;
  initial_equity: number;
  cash: number;
  realized_pnl: number;
  status: string;
  last_price: number;
  last_time_ms: number;
  created_at: string;
  updated_at: string;
  equity: number;
  unrealized_pnl: number;
  open_position: ReplayPosition | null;
  fills: ReplayFill[];
  fee_bps?: number;
  slippage_bps?: number;
}

/** Result of replaying a strategy over stored candles. */
export interface StrategyBacktest {
  symbol: string;
  interval: string;
  bars: number;
  final_equity: number;
  total_return_pct: number;
  win_rate_pct: number | null;
  max_drawdown_pct: number;
  exposure_pct: number;
  fills: { side: string; open_time_ms: number; price: number; reason: string }[];
  trades: {
    entry_time_ms: number;
    entry_price: number;
    exit_time_ms: number;
    exit_price: number;
    pnl_pct: number;
  }[];
  equity_curve: { open_time_ms: number; equity: number }[];
}

/** One copilot chat thread. */
export interface CopilotConversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

/** The tool a copilot turn used; a draft turn also names its draft. */
export interface CopilotTool {
  tool: string;
  path: string;
  params: Record<string, string>;
  draft_id?: string;
}

/** One copilot turn; ``tool`` records the read the answer used. */
export interface CopilotMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  tool: CopilotTool | null;
  created_at: string;
}

/** A proposed write that only the user's confirmation can execute. */
export interface CopilotDraft {
  id: string;
  conversation_id: string;
  kind: string;
  payload: Record<string, unknown>;
  status: 'pending' | 'confirmed' | 'cancelled' | string;
  summary: string;
  created_at: string;
  updated_at: string;
}

export interface CopilotDraftResolution {
  draft_id: string;
  kind: string;
  status: string;
  resource_id: string | null;
}

export interface CopilotReply {
  message: CopilotMessage;
  tool: CopilotTool | null;
  draft: CopilotDraft | null;
}

/** One frame of the copilot's SSE turn. */
export type CopilotStreamEvent =
  | { type: 'status'; stage: string }
  | { type: 'tool'; tool: CopilotTool }
  | { type: 'draft'; draft: CopilotDraft }
  | { type: 'answer'; text: string }
  | {
      type: 'done';
      message: CopilotMessage;
      tool: CopilotTool | null;
      draft: CopilotDraft | null;
    }
  | { type: 'error'; detail: string };

export interface CopilotUsageDay {
  day: string;
  tokens: number;
  cost_usd: number;
}

export interface CopilotUsage {
  days: number;
  start_day: string;
  end_day: string;
  daily: CopilotUsageDay[];
  total_tokens: number;
  total_cost_usd: number;
  active_days: number;
  today_tokens: number;
  today_cost_usd: number;
  token_limit: number;
  cost_limit_usd: number;
  tokens_remaining: number | null;
  cost_remaining_usd: number | null;
}

/** A large print aligned to the candle whose window contains it. */
export interface PrintMarker {
  time_ms: number;
  price: number;
  buy: boolean;
  notional: number;
}

/** One paper fill across the tenant's portfolios, read for the chart. */
export interface PaperFillMarker {
  portfolio_id: string;
  side: string;
  price: number;
  size: number;
  notional: number;
  fill_time_ms: number;
}

export interface IndicatorPoint {
  time_ms: number;
  value: number;
}

/** Series returned by the batched indicator read, keyed by indicator type. */
export type IndicatorSeries = Record<string, IndicatorPoint[]>;

export type Comparator =
  | "above"
  | "below"
  | "crosses_above"
  | "crosses_below"
  | "pct_change_above"
  | "pct_change_below"
  | "rsi_above"
  | "rsi_below"
  | "spread_above"
  | "spread_below"
  | "spread_zscore_above"
  | "spread_percentile_above"
  | "spread_percentile_below"
  | "delta_divergence"
  | "absorption"
  | "funding_above"
  | "funding_below"
  | "liquidation_above"
  | "liquidation_below"
  | "book_imbalance_above"
  | "book_imbalance_below"
  | "large_print_above"
  | "large_print_below"
  | "drawdown_pct_above"
  | "drawdown_pct_below"
  | "volume_spike_above"
  | "volume_spike_below";

export type RuleCondition = {
  type: "condition";
  symbol: string;
  symbol_b?: string | null;
  comparator: Comparator;
  threshold: number;
  window_seconds?: number | null;
};

export type RuleExpression =
  | RuleCondition
  | { type: "and"; children: RuleExpression[] }
  | { type: "or"; children: RuleExpression[] }
  | { type: "not"; child: RuleExpression };

export interface AlertRule {
  id: string;
  tenant_id: string;
  symbol: string;
  symbol_b?: string | null;
  comparator: Comparator;
  threshold: number;
  status: string;
  created_at: string;
  updated_at: string;
  interval: string;
  window_seconds: number | null;
  cooldown_seconds: number;
  expression?: RuleExpression | null;
  schema_version?: number;
  paper_action?: string | null;
  paper_portfolio_id?: string | null;
  snoozed_until?: string | null;
}

export interface AlertTrigger {
  id: string;
  tenant_id: string;
  rule_id: string;
  symbol: string;
  symbol_b?: string | null;
  comparator: string;
  threshold: number;
  current_value: number;
  triggered_at: string;
  acknowledged: boolean;
  interval: string;
  window_seconds: number | null;
  expression?: RuleExpression | null;
  matched_symbol?: string | null;
}

export interface AlertTemplate {
  id: string;
  name: string;
  description: string;
  comparator: Comparator;
  threshold: number | null;
  window_seconds: number | null;
  interval: string;
  cooldown_seconds: number;
}

export interface Watchlist {
  id: string;
  tenant_id: string;
  name: string;
  symbols: string[];
  created_at?: string;
}

export type BackfillStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface BackfillJob {
  id: string;
  tenant_id: string;
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  status: BackfillStatus;
  imported: number;
  stored: number;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export type BacktestStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface BacktestTrigger {
  open_time_ms: number;
  close: number;
  value: number;
}

/** Synchronous rule evaluation for the replay timeline. */
export interface ReplayTriggers {
  rule_id: string;
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  trigger_count: number;
  triggers: BacktestTrigger[];
}

/** What an unsaved rule would have done over the previewed window. */
export interface AlertPreview {
  symbol: string;
  comparator: string;
  interval: string;
  bars: number;
  trigger_count: number;
  triggers: BacktestTrigger[];
  warmup_bars: number;
  window_fits_history: boolean;
  evaluation: string;
  note: string;
}

export interface ForwardReturn {
  mean_pct: number | null;
  win_rate_pct: number | null;
  samples: number;
}

export interface BacktestMetrics {
  bars: number;
  trigger_count: number;
  triggers: BacktestTrigger[];
  triggers_truncated: boolean;
  warmup_bars: number;
  window_fits_history: boolean;
  forward_returns: Record<string, ForwardReturn>;
  max_adverse_excursion_pct: number | null;
  longest_quiet_seconds: number | null;
  evaluation: string;
  note: string;
  symbol_b: string | null;
  aligned_bars: number | null;
}

export interface BacktestRun {
  id: string;
  tenant_id: string;
  rule_id: string;
  symbol: string;
  symbol_b: string | null;
  interval: string;
  comparator: string;
  threshold: number;
  window_seconds: number | null;
  cooldown_seconds: number;
  from_ms: number;
  to_ms: number;
  status: BacktestStatus;
  bars: number;
  trigger_count: number;
  result: BacktestMetrics | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** One grid combination from a walk-forward optimization. */
export interface OptimizationRow {
  threshold: number;
  window_seconds: number | null;
  in_sample_triggers: number;
  out_sample_triggers: number;
  in_sample_score: number | null;
  out_sample_score: number | null;
  /** In-sample minus out-of-sample score; large positive values smell of overfitting. */
  overfit_delta: number | null;
}

export interface OptimizationResult {
  train_fraction: number;
  split_ms: number;
  combinations: number;
  completed: number;
  best: OptimizationRow | null;
  rows: OptimizationRow[];
}

/** The values swept around a rule's current parameters. */
export interface OptimizationGrid {
  thresholds?: number[];
  windows?: number[];
}

export interface OptimizationRun {
  id: string;
  tenant_id: string;
  rule_id: string;
  symbol: string;
  symbol_b: string | null;
  interval: string;
  comparator: string;
  threshold: number;
  window_seconds: number | null;
  cooldown_seconds: number;
  from_ms: number;
  to_ms: number;
  status: BacktestStatus;
  combinations: number;
  completed: number;
  best: OptimizationRow | null;
  result: OptimizationResult | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** One strategy optimization combination on both sides of the split. */
export interface StrategyOptimizationRow {
  entry_threshold: number;
  exit_threshold: number;
  in_sample_return_pct: number;
  out_sample_return_pct: number;
  in_sample_trades: number;
  out_sample_trades: number;
  in_sample_drawdown_pct: number;
  out_sample_drawdown_pct: number;
  overfit_delta: number;
}

/** A queued or finished walk-forward sweep of a saved strategy. */
export interface StrategyOptimizationRun {
  id: string;
  tenant_id: string;
  strategy_id: string | null;
  symbol: string;
  interval: string;
  grid: { entry_thresholds?: number[]; exit_thresholds?: number[] };
  train_fraction: number;
  from_ms: number;
  to_ms: number;
  status: BacktestStatus;
  combinations: number;
  completed: number;
  best: StrategyOptimizationRow | null;
  result: { rows?: StrategyOptimizationRow[]; note?: string } | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** A named, tenant-owned screener filter set. */
export interface ScreenerScreen {
  id: string;
  tenant_id: string;
  name: string;
  filters: Record<string, unknown>;
  created_at: string;
}

/** One symbol's row from the market screener. */
export interface ScreenerRow {
  symbol: string;
  close: number;
  return_1h_pct: number | null;
  return_24h_pct: number | null;
  return_7d_pct: number | null;
  rsi: number | null;
  atr_pct: number | null;
  /** Standard deviations from the symbol's own recent volume mean. */
  volume_zscore: number | null;
  /** Standard deviations from the symbol's own recent 24h-return mean. */
  return_24h_zscore: number | null;
  /** Metrics that crossed the requested sigma threshold: "return" or "volume". */
  anomalies: string[];
  sparkline: number[];
}

/** A screener snapshot; rows arrive ranked by 24-hour return, strongest first. */
export interface ScreenerSnapshot {
  interval: string;
  sigma: number;
  from_ms: number;
  to_ms: number;
  rows: ScreenerRow[];
}

export interface LeaderboardRow {
  symbol: string;
  close: number;
  return_pct: number | null;
  volume: number;
}

export interface LeaderboardResult {
  interval: string;
  lookback_days: number;
  direction: string;
  from_ms: number;
  to_ms: number;
  rows: LeaderboardRow[];
}

export interface TickerRow {
  symbol: string;
  last: number;
  change_pct: number | null;
  high: number;
  low: number;
  volume: number;
  buy_volume: number;
}

export interface TickerResult {
  interval: string;
  window_hours: number;
  from_ms: number;
  to_ms: number;
  rows: TickerRow[];
}

export interface VolumeLeaderRow {
  symbol: string;
  close: number;
  volume: number;
  buy_volume: number;
  change_pct: number | null;
}

export interface VolumeLeadersResult {
  interval: string;
  lookback_days: number;
  from_ms: number;
  to_ms: number;
  rows: VolumeLeaderRow[];
}

export interface SentimentComponent {
  key: string;
  label: string;
  score: number | null;
  weight: number;
  value: number | null;
}

export interface SentimentPoint {
  ts_ms: number;
  score: number;
  label: string;
}

export interface SentimentSymbolRow {
  symbol: string;
  close: number;
  return_pct: number | null;
  volatility_pct: number | null;
  buy_ratio: number | null;
}

export interface SentimentReport {
  interval: string;
  lookback_days: number;
  from_ms: number;
  to_ms: number;
  available: boolean;
  score: number | null;
  label: string;
  components: SentimentComponent[];
  history: SentimentPoint[];
  symbols_evaluated: number;
  rows: SentimentSymbolRow[];
}

export interface DcaBuy {
  index: number;
  ts_ms: number;
  price: number;
  investment_usd: number;
  fee_usd: number;
  units: number;
  cumulative_units: number;
  cumulative_invested_usd: number;
}

export interface DcaCurvePoint {
  ts_ms: number;
  invested_usd: number;
  value_usd: number;
}

export interface DcaLumpSum {
  invested_usd: number;
  fee_usd: number;
  units: number;
  entry_price: number;
  average_cost: number;
  final_value_usd: number;
  return_usd: number;
  return_pct: number;
}

export interface DcaSimulation {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  investment_usd: number;
  every_bars: number;
  fee_bps: number;
  contributions: number;
  total_invested_usd: number;
  total_fees_usd: number;
  units: number;
  average_cost: number;
  final_price: number;
  final_ts_ms: number;
  final_value_usd: number;
  return_usd: number;
  return_pct: number;
  lump_sum: DcaLumpSum;
  buys: DcaBuy[];
  curve: DcaCurvePoint[];
}

export interface DcaSimulationRequest {
  symbol: string;
  interval?: string;
  lookback_days?: number;
  investment_usd: number;
  every_bars?: number;
  max_contributions?: number;
  fee_bps?: number;
  to_ms?: number;
}

/** One pair of the correlation matrix, upper triangle only. */
export interface CorrelationPair {
  a: string;
  b: string;
  /** Pearson correlation of aligned log returns; null on thin overlap or flat prices. */
  correlation: number | null;
  overlap: number;
}

/** A symbol's window return against the benchmark, in percentage points. */
export interface RelativeStrength {
  symbol: string;
  return_pct: number | null;
  benchmark_return_pct: number | null;
  excess_pct: number | null;
}

export interface CorrelationSnapshot {
  interval: string;
  from_ms: number;
  to_ms: number;
  benchmark: string;
  min_bars: number;
  symbols: string[];
  pairs: CorrelationPair[];
  relative_strength: RelativeStrength[];
  /** Groups joined by pairs at or above the cluster threshold; singletons included. */
  clusters: string[][];
}

export interface SymbolSummary {
  symbol: string;
  first_open_time_ms: number;
  last_open_time_ms: number;
  candle_count: number;
  intervals: string[];
}

export interface AssetSearchCoin {
  id: string;
  name: string;
  symbol: string;
  market_cap_rank: number | null;
  pairs: string[];
}

export interface MarketPairOption {
  symbol: string;
  base_symbol: string;
  quote_symbol: string;
  exchanges: string[];
}

export interface MarketPairCoin {
  id: string;
  name: string;
  symbol: string;
  market_cap_rank: number | null;
  pairs: MarketPairOption[];
}

export type NotificationChannelKind = "email" | "slack" | "telegram" | "webhook" | "discord";

export interface NotificationChannel {
  id: string;
  tenant_id: string;
  name: string;
  kind: NotificationChannelKind;
  config: Record<string, unknown>;
  enabled: boolean;
  secret_configured: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface NotificationSettings {
  tenant_id: string;
  quiet_hours_enabled: boolean;
  quiet_start_minute: number;
  quiet_end_minute: number;
  timezone: string;
  digest_enabled: boolean;
  digest_hour: number;
}

export interface NotificationDelivery {
  id: string;
  rule_id: string;
  trigger_id: string;
  channel_id: string | null;
  status: string;
  attempts: number;
  last_error: string | null;
  created_at: string;
  sent_at: string | null;
}

export interface DeliveryAttempt {
  id: string;
  outbox_id: string;
  attempt: number;
  status: string;
  error: string | null;
  attempted_at: string;
}

export interface NotificationDigest {
  id: string;
  channel_id: string;
  digest_date: string;
  trigger_count: number;
  status: string;
  error: string | null;
  created_at: string;
  sent_at: string | null;
}

/** One three-candle imbalance and how much later price consumed it. */
export interface FairValueGap {
  kind: "bullish" | "bearish";
  top: number;
  bottom: number;
  open_time_ms: number;
  filled_pct: number;
  mitigated: boolean;
  filled: boolean;
  mitigated_at_ms: number | null;
}

/** The last opposite candle before a displacement and its state. */
export interface OrderBlock {
  kind: "bullish" | "bearish";
  top: number;
  bottom: number;
  open_time_ms: number;
  mitigated: boolean;
  invalidated: boolean;
  mitigated_at_ms: number | null;
}

/** Fair value gaps, order blocks, and the nearest live gap each side. */
export interface SmcReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  close: number;
  fvgs: FairValueGap[];
  order_blocks: OrderBlock[];
  nearest_gap_above: FairValueGap | null;
  nearest_gap_below: FairValueGap | null;
}

/** One rung of the Fibonacci retracement/extension ladder. */
export interface FibLevel {
  ratio: number;
  label: string;
  price: number;
  kind: "retracement" | "extension";
}

/** The active swing the Fibonacci ladder is anchored to. */
export interface FibLeg {
  direction: "up" | "down";
  origin_ms: number;
  end_ms: number;
  low: number;
  high: number;
  change_pct: number;
}

/** The ladder plus where the latest close sits in it. */
export interface FibonacciReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  close: number;
  leg: FibLeg | null;
  levels: FibLevel[];
  current_zone: string | null;
  retracement_pct: number | null;
  nearest_level: FibLevel | null;
  distance_pct: number | null;
}

/** One UTC session window over the candle series. */
export interface SessionStats {
  key: string;
  label: string;
  start_hour: number;
  end_hour: number;
  bars: number;
  volume: number;
  volume_share_pct: number;
  mean_return_pct: number | null;
  volatility_pct: number | null;
  high: number | null;
  low: number | null;
  range_pct: number | null;
  vwap: number | null;
  hit_rate_pct: number | null;
}

/** All sessions plus the totals and the extremes. */
export interface SessionsReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  returns: number;
  total_volume: number;
  sessions: SessionStats[];
  best: SessionStats | null;
  worst: SessionStats | null;
}

/** Percentiles across paths at one forward step. */
export interface MonteCarloStep {
  step: number;
  p5: number;
  p25: number;
  p50: number;
  p75: number;
  p95: number;
}

/** The final-step distribution and its probabilities. */
export interface MonteCarloTerrminal {
  p5: number;
  p25: number;
  p50: number;
  p75: number;
  p95: number;
  prob_gain_pct: number;
  prob_gain_5_pct: number;
  prob_loss_5_pct: number;
  median_max_drawdown_pct: number;
}

/** The forward cone and the evidence behind it. */
export interface MonteCarloReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  start_price: number;
  returns_sampled: number;
  horizon: number;
  paths: number;
  seed: number;
  steps: MonteCarloStep[];
  terminal: MonteCarloTerrminal | null;
}

/** One pattern's forward performance at one horizon. */
export interface PatternHorizon {
  horizon: number;
  samples: number;
  mean_return_pct: number | null;
  edge_pct: number | null;
  win_rate_pct: number | null;
}

/** One pattern's hits and per-horizon statistics. */
export interface PatternEdge {
  pattern: string;
  direction: "bullish" | "bearish" | "neutral";
  hits: number;
  horizons: PatternHorizon[];
}

/** Every detected pattern, ranked by its 3-bar edge. */
export interface PatternStatsReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  hits: number;
  horizons: number[];
  rows: PatternEdge[];
}

/** One lag's mean rescaled range, the evidence behind the Hurst fit. */
export interface HurstPoint {
  lag: number;
  chunks: number;
  mean_rs: number;
}

/** Hurst estimate with its label and regression quality. */
export interface HurstReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  returns: number;
  min_lag: number;
  max_lag: number;
  hurst: number | null;
  classification: "trending" | "random" | "mean-reverting" | "insufficient";
  r_squared: number | null;
  points: HurstPoint[];
}

/** One bar's high-low spread estimate in basis points. */
export interface LiquidityPoint {
  open_time_ms: number;
  corwin_schultz_bps: number;
}

/** Spread distribution, the Roll estimate, and the implied grade. */
export interface LiquidityReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  samples: number;
  mean_bps: number | null;
  median_bps: number | null;
  p25_bps: number | null;
  p75_bps: number | null;
  roll_bps: number | null;
  grade: "tight" | "normal" | "wide" | "unknown";
  points: LiquidityPoint[];
}

/** One horizon's realized-volatility distribution and current rank. */
export interface ConeRow {
  horizon: number;
  samples: number;
  current_vol_pct: number | null;
  percentile: number | null;
  min_vol_pct: number | null;
  median_vol_pct: number | null;
  max_vol_pct: number | null;
  expected_move_pct: number | null;
  label: "calm" | "normal" | "elevated" | "extreme" | "insufficient";
}

/** Every requested horizon with its rank and expected move. */
export interface VolatilityConeReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  returns: number;
  horizons: number[];
  rows: ConeRow[];
}

/** One output bar of an alternative chart form. */
export interface TransformedBar {
  open_time_ms: number;
  open: number;
  high: number;
  low: number;
  close: number;
  direction: "up" | "down" | null;
}

/** The transformed series plus the parameters it was built with. */
export interface ChartTypesReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  kind: "heikin-ashi" | "renko" | "kagi";
  source_bars: number;
  output_bars: number;
  truncated: boolean;
  brick_size: number | null;
  reversal_size: number | null;
  bars: TransformedBar[];
}

/** One clustered liquidation flush and what happened after it. */
export interface CascadeEvent {
  direction: "long-liquidation" | "short-liquidation";
  start_ms: number;
  end_ms: number;
  bars: number;
  volume: number;
  max_wick_pct: number;
  low: number;
  high: number;
  follow_through_pct: number | null;
}

/** Every event in the window with the thresholds that produced them. */
export interface CascadesReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  wick_body_ratio: number;
  wick_atr: number;
  volume_mult: number;
  follow_bars: number;
  long_events: number;
  short_events: number;
  events: CascadeEvent[];
}

/** One filtered bar from the Kalman trend filter. */
export interface KalmanPoint {
  open_time_ms: number;
  level: number;
  slope: number;
  /** One standard deviation of the next observation. */
  sigma: number;
  trend: "up" | "down" | "flat";
}

/** The filtered window with the parameters that produced it. */
export interface KalmanReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  responsiveness: number;
  measurement_std: number;
  process_noise: number;
  final_level: number;
  final_slope: number;
  final_slope_pct: number;
  slope_std: number;
  trend: "up" | "down" | "flat";
  up_bars: number;
  down_bars: number;
  flat_bars: number;
  points: KalmanPoint[];
}

/** The fitted GARCH(1,1) model with its annualized forecast path. */
export interface GarchReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  returns: number;
  horizon: number;
  omega: number;
  alpha: number;
  beta: number;
  persistence: number;
  log_likelihood: number;
  long_run_vol: number;
  latest_vol: number;
  realized_vol: number;
  forecast: number[];
  terminal_vol: number;
}

/** One equal-volume bucket and the flow it contained. */
export interface VpinBucket {
  index: number;
  buy_volume: number;
  sell_volume: number;
  imbalance: number;
}

/** The window's volume-bucketed toxicity read with every bucket. */
export interface VpinReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  buckets: number;
  bucket_volume: number;
  volume: number;
  buy_share: number;
  mean_vpin: number;
  latest_vpin: number;
  max_vpin: number;
  toxicity: "toxic" | "elevated" | "calm";
  points: VpinBucket[];
}

/** One bar's return paired with its normalized signed flow. */
export interface ImpactPoint {
  open_time_ms: number;
  return_bps: number;
  flow: number;
}

/** The flow-impact regression with its fit quality and label. */
export interface KyleLambdaReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  returns: number;
  skipped: number;
  mean_volume: number;
  buy_share: number;
  lambda_bps: number;
  intercept_bps: number;
  stderr: number;
  t_stat: number;
  r_squared: number;
  impact_1sigma_bps: number;
  impact_label: "flow-driven" | "mixed" | "noise-dominated";
  points: ImpactPoint[];
}

/** One close's stretch against the fitted process. */
export interface HalfLifePoint {
  open_time_ms: number;
  z_score: number;
}

/** The OU fit: reversion speed, stretch, and the band it implies. */
export interface HalfLifeReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  prices: number;
  skipped: number;
  phi: number;
  theta: number;
  half_life: number | null;
  long_run_price: number;
  sigma: number;
  stationary_sigma: number;
  z_score: number;
  band_lower: number;
  band_upper: number;
  label: "mean_reverting" | "random_walk" | "trending";
  points: HalfLifePoint[];
}

/** One ordinal pattern and how often it occurred. */
export interface PatternShare {
  pattern: string;
  count: number;
  share: number;
}

/** The ordinal-pattern entropy gauge with its distribution. */
export interface EntropyReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  order: number;
  windows: number;
  skipped: number;
  ties: number;
  entropy: number;
  max_entropy: number;
  normalized: number;
  predictability: number;
  effective_patterns: number;
  dominant_pattern: string;
  dominant_share: number;
  distribution: PatternShare[];
}

/** One regime's persistence, duration, and outgoing probabilities. */
export interface RegimeRow {
  state: "down" | "flat" | "up";
  observations: number;
  transitions: number;
  persistence: number;
  expected_duration: number | null;
  stationary: number;
  next_down: number;
  next_flat: number;
  next_up: number;
}

/** The regime transition chain with its stationary distribution. */
export interface MarkovRegimeReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  returns: number;
  threshold_bps: number;
  switching_rate: number;
  current_state: "down" | "flat" | "up";
  next_state: "down" | "flat" | "up";
  next_state_probability: number;
  counts: number[][];
  states: RegimeRow[];
}

/** The cointegration pair fit and the trading signal it implies. */
export interface CointegrationReport {
  symbol: string;
  symbol_b: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  skipped: number;
  hedge_ratio: number;
  intercept: number;
  adf_stat: number;
  adf_critical_5: number;
  adf_critical_10: number;
  stationary: boolean;
  half_life: number | null;
  spread_mean: number;
  spread_std: number;
  z_score: number;
  signal: "long-spread" | "short-spread" | "neutral";
}

/** Correlation at one lag; positive lag means the first symbol leads. */
export interface LagCorrelation {
  lag: number;
  correlation: number;
  pairs: number;
}

/** The full lag profile and its strongest entry. */
export interface LeadLagReport {
  symbol: string;
  symbol_b: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  returns: number;
  skipped: number;
  max_lag: number;
  best_lag: number;
  best_corr: number;
  zero_lag_corr: number;
  direction: "symbol leads" | "symbol_b leads" | "synchronous";
  profile: LagCorrelation[];
}

/** One valid depth snapshot summarized. */
export interface ImbalancePoint {
  ts_ms: number;
  imbalance: number;
  spread_bps: number;
  mid: number;
  best_bid_size: number;
  best_ask_size: number;
}

/** The window's book-pressure summary with each contributing snapshot. */
export interface BookImbalanceReport {
  symbol: string;
  snapshots: number;
  skipped: number;
  sources: string[];
  mean_imbalance: number;
  median_imbalance: number;
  latest_imbalance: number;
  trend: number;
  pressure: "buyers" | "sellers" | "balanced";
  mean_spread_bps: number;
  latest_spread_bps: number;
  mid_drift_bps: number;
  best_bid_size: number;
  best_ask_size: number;
  points: ImbalancePoint[];
}

/** One confirmed swing pivot, labeled against the previous same-kind pivot. */
export interface PaSwing {
  kind: 'high' | 'low';
  price: number;
  open_time_ms: number;
  /** When the pivot's fractal window completed, so it was usable. */
  confirmed_at_ms: number;
  label: 'HH' | 'HL' | 'LH' | 'LL' | null;
}

/** One nearby analysis object reinforcing (or contradicting) an anchor. */
export interface PaConfluenceFactor {
  source: 'levels' | 'smc' | 'fibonacci' | 'candle' | 'mtf';
  detail: string;
  distance_pct: number;
  direction: 'bullish' | 'bearish' | 'neutral';
}

/** One candle close through a confirmed swing level. */
export interface PaStructureEvent {
  kind: 'bos' | 'choch';
  direction: 'bullish' | 'bearish';
  level: number;
  swing_time_ms: number;
  open_time_ms: number;
  close: number;
  confluence: PaConfluenceFactor[];
}

/** Market structure for one candle window. */
export interface PaStructure {
  trend: 'up' | 'down' | 'range';
  bias: 'bullish' | 'bearish' | 'neutral';
  swings: PaSwing[];
  events: PaStructureEvent[];
}

/** One anchor of a drawn pattern or trendline. */
export interface PaPatternPoint {
  open_time_ms: number;
  price: number;
}

/** One classical chart pattern and its lifecycle state. */
export interface PaChartPattern {
  name: string;
  family: 'reversal' | 'continuation' | 'bilateral';
  direction: 'bullish' | 'bearish' | 'neutral';
  status: 'forming' | 'confirmed' | 'invalidated';
  points: PaPatternPoint[];
  trigger: number | null;
  invalidation: number | null;
  target: number | null;
  breakout_ms: number | null;
  touches: number;
  confluence: PaConfluenceFactor[];
}

/** One fitted support/resistance line with its parallel channel. */
export interface PaTrendline {
  kind: 'support' | 'resistance';
  slope_per_bar: number;
  start_ms: number;
  end_ms: number;
  points: PaPatternPoint[];
  touches: number;
  broken: boolean;
  broken_at_ms: number | null;
  channel_offset: number | null;
  channel_points: PaPatternPoint[];
}

/** One timeframe's structural reading. */
export interface PaMtfInterval {
  interval: string;
  bars: number;
  trend: 'up' | 'down' | 'range';
  last_event: 'bos' | 'choch' | null;
  bias: 'bullish' | 'bearish' | 'neutral';
  score: number;
}

/** Duration-weighted agreement across timeframes. */
export interface PaMtfConsensus {
  score: number;
  label: 'bullish' | 'bearish' | 'mixed';
  aligned: number;
  total: number;
}

/** Multi-timeframe structure alignment with named conflicts. */
export interface PaMtfReport {
  intervals: PaMtfInterval[];
  consensus: PaMtfConsensus;
  conflicts: string[];
}

/** The complete price-action read for one candle window. */
export interface PriceActionReport {
  symbol: string;
  interval: string;
  from_ms: number;
  to_ms: number;
  bars: number;
  close: number;
  structure: PaStructure;
  patterns: PaChartPattern[];
  trendlines: PaTrendline[];
  mtf: PaMtfReport;
}

export type PortfolioSide = 'long' | 'short';

export interface Portfolio {
  id: string;
  tenant_id: string;
  name: string;
  created_at: string;
  updated_at: string;
}

export interface PortfolioPosition {
  id: string;
  portfolio_id: string;
  tenant_id: string;
  symbol: string;
  side: PortfolioSide;
  quantity: number;
  average_cost: number;
  realized_pnl: number;
  opened_at: string;
  closed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PortfolioDetail extends Portfolio {
  positions: PortfolioPosition[];
}

export interface PortfolioValuationPosition {
  symbol: string;
  side: PortfolioSide;
  quantity: number;
  average_cost: number;
  price: number;
  market_value: number;
  cost_basis: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  allocation_pct: number;
}

export interface PortfolioValuation {
  as_of_ms: number;
  positions: PortfolioValuationPosition[];
  total_market_value: number;
  total_cost_basis: number;
  total_unrealized_pnl: number;
  missing_symbols: string[];
}

/** Risk read for a set of holdings: concentration, VaR, and benchmark beta. */
export interface RebalanceRow {
  symbol: string;
  side: string;
  quantity: number;
  price: number;
  value: number;
  current_weight: number;
  target_weight: number;
  delta_value: number;
  delta_quantity: number;
  action: 'buy' | 'sell' | 'hold';
}

export interface RebalanceResult {
  total_value: number;
  rows: RebalanceRow[];
}

export interface PortfolioDriftRow {
  symbol: string;
  side: string;
  value: number;
  current_weight: number;
  target_weight: number;
  drift_pct: number;
}

export interface PortfolioDriftResult {
  total_value: number;
  max_abs_drift_pct: number;
  rows: PortfolioDriftRow[];
}

export interface PortfolioRisk {
  as_of_ms: number;
  bars: number;
  holdings: number;
  top_holding_pct: number;
  hhi: number;
  var_95_pct: number;
  var_95: number;
  beta: number | null;
  benchmark: string;
  missing_symbols: string[];
}

export interface PortfolioSnapshot {
  id: string;
  portfolio_id: string;
  total_market_value: number;
  total_cost_basis: number;
  total_unrealized_pnl: number;
  as_of_ms: number;
  created_at: string;
}

export type AnomalyKind =
  | 'volume_spike'
  | 'volatility_burst'
  | 'price_jump'
  | 'spread_blowout'
  | 'large_print';

export interface Anomaly {
  symbol: string;
  kind: AnomalyKind;
  open_time_ms: number;
  price: number;
  value: number;
  mean: number;
  stddev: number;
  score: number;
  severity: 'high' | 'extreme';
}

export interface AnomalyParams {
  interval?: string;
  days?: number;
  sigma?: number;
  benchmark?: string;
  symbol?: string;
}

export interface DerivativeSample {
  symbol: string;
  ts_ms: number;
  funding_rate: number;
  annualized_funding_pct: number;
  mark_price: number | null;
  open_interest: number | null;
  long_short_ratio: number | null;
  source: string;
}

export interface AlertCoverageRow {
  symbol: string;
  active_rules: number;
  snoozed_rules: number;
  paused_rules: number;
  total_rules: number;
  covered: boolean;
  last_trigger_ms: number | null;
  next_snooze_ms: number | null;
}

export interface AlertCoverageResponse {
  now_ms: number;
  rows: AlertCoverageRow[];
}

export interface FundingCarryResponse {
  symbol: string;
  position: string;
  hours: number;
  periods: number;
  notional: number;
  samples_used: number;
  mean_rate: number;
  latest_rate: number;
  annualized_funding_pct: number;
  projected_carry: number;
  break_even_move_pct: number;
  consistency_pct: number;
}

export interface ShareLink {
  id: string;
  target_type: string;
  target_id: string | null;
  title: string;
  token: string;
  path: string;
  created_at: string;
  expires_at: string | null;
  revoked_at: string | null;
}

export interface PublicShare {
  id: string;
  target_type: string;
  target_id: string | null;
  title: string;
  snapshot: Record<string, unknown>;
  created_at: string;
  expires_at: string | null;
}

export interface MarketDigest {
  id: string;
  digest_date: string;
  status: string;
  created_at: string;
}

export interface MarketDigestDetail extends MarketDigest {
  content: string;
}

export interface MarketDigestSettings {
  enabled: boolean;
  hour: number;
}

/** What-if stress read for manually tracked holdings. */
export interface PortfolioStressPosition {
  symbol: string;
  side: PortfolioSide;
  quantity: number;
  base_price: number;
  shocked_price: number;
  base_value: number;
  shocked_value: number;
  pnl: number;
  base_weight_pct: number;
  shocked_weight_pct: number;
}

export interface PortfolioStress {
  as_of_ms: number;
  benchmark: string;
  benchmark_shock_pct: number | null;
  positions: PortfolioStressPosition[];
  base_market_value: number;
  stressed_market_value: number;
  pnl: number;
  pnl_pct: number;
  missing_symbols: string[];
}

/** A tenant's alert trigger aligned to a chart candle. */

export interface TriggerSummaryDay {
  day: string;
  triggers: number;
}

export interface TriggerSummarySymbol {
  symbol: string;
  triggers: number;
}

export interface TriggerSummary {
  days: number;
  from_ms: number;
  to_ms: number;
  total: number;
  by_day: TriggerSummaryDay[];
  symbols: TriggerSummarySymbol[];
}

export interface TriggerRuleStat {
  rule_id: string;
  triggers: number;
  last_triggered_at: string | null;
  symbols: string[];
}

export interface TriggerStats {
  days: number;
  from_ms: number;
  to_ms: number;
  total: number;
  rules: TriggerRuleStat[];
}
export interface AlertTriggerMarker {
  id: string;
  rule_id: string;
  symbol: string;
  comparator: string;
  threshold: number;
  current_value: number;
  price: number;
  triggered_at_ms: number;
  interval: string;
}

export interface TriggerMarkerReport {
  symbol: string;
  count: number;
  markers: AlertTriggerMarker[];
}
