export interface Candle {
  open_time_ms: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

/** One basis-point spread point for a pair of venues. */
export interface SpreadPoint {
  time_ms: number;
  bps: number;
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
  | "spread_zscore_above";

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
}

export interface BacktestRun {
  id: string;
  tenant_id: string;
  rule_id: string;
  symbol: string;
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

export interface SymbolSummary {
  symbol: string;
  first_open_time_ms: number;
  last_open_time_ms: number;
  candle_count: number;
  intervals: string[];
}
