"""Response models for the query API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CandleOut(BaseModel):
    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    # Taker-buy part of volume. Zero for candles written before trade-based
    # ingestion, which then read as all taker sell.
    buy_volume: float = 0.0


class LargePrintOut(BaseModel):
    ts_ms: int
    price: float
    size: float
    # True when the taker was the buyer.
    buy: bool
    notional: float


class LargePrintListOut(BaseModel):
    prints: list[LargePrintOut]


class DepthLevelOut(BaseModel):
    price: float
    size: float


class DepthSnapshotOut(BaseModel):
    ts_ms: int
    source: str
    bids: list[DepthLevelOut]
    asks: list[DepthLevelOut]
    # Resting-size imbalance in [-1, 1]; positive means bids dominate.
    imbalance: float


class DepthOut(BaseModel):
    symbol: str
    snapshots: list[DepthSnapshotOut]


class LiquidationOut(BaseModel):
    """One forced order; side names the liquidated position."""

    symbol: str
    ts_ms: int
    source: str
    side: str
    price: float
    size: float


class LiquidationsOut(BaseModel):
    symbol: str
    liquidations: list[LiquidationOut]


class LiquidationHeatmapCellOut(BaseModel):
    """One price band × time slice of forced-order notional."""

    price_bucket: int
    time_bucket: int
    long_notional: float
    short_notional: float
    notional: float
    count: int


class LiquidationHeatmapOut(BaseModel):
    symbol: str
    from_ms: int
    to_ms: int
    price_min: float
    price_max: float
    price_buckets: int
    time_buckets: int
    max_notional: float
    cells: list[LiquidationHeatmapCellOut]


class OrderFlowRowOut(BaseModel):
    open_time_ms: int
    close: float
    volume: float
    buy_volume: float
    sell_volume: float
    delta: float
    cumulative_delta: float
    buy_ratio: float | None
    divergence: str | None


class OrderFlowOut(BaseModel):
    """Order-flow rows plus the window summary the panel headlines."""

    symbol: str
    total_delta: float
    buy_volume: float
    sell_volume: float
    bullish_divergences: int
    bearish_divergences: int
    rows: list[OrderFlowRowOut]


class FootprintLevelOut(BaseModel):
    price_low: float
    price_high: float
    buy_volume: float
    sell_volume: float
    delta: float


class FootprintBarOut(BaseModel):
    open_time_ms: int
    close: float
    volume: float
    buy_volume: float
    sell_volume: float
    delta: float
    delta_ratio: float | None
    absorption: str | None
    levels: list[FootprintLevelOut]


class FootprintOut(BaseModel):
    """Per-price-bucket footprint rows plus the window summary."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bins: int
    bucket_size: float
    price_low: float
    price_high: float
    bars: list[FootprintBarOut]
    total_delta: float
    buy_volume: float
    sell_volume: float
    bullish_absorptions: int
    bearish_absorptions: int


class IndicatorPointOut(BaseModel):
    time_ms: int
    value: float


class IndicatorBatchOut(BaseModel):
    """Several indicator series computed from one candle read."""

    series: dict[str, list[IndicatorPointOut]]


class ScreenerRowOut(BaseModel):
    """One symbol's screener metrics.

    ``anomalies`` names the metric that crossed the threshold (``return`` or
    ``volume``); a metric whose z-score is ``null`` had too little history to
    judge, so it never produces a badge.
    """

    symbol: str
    close: float
    return_1h_pct: float | None
    return_24h_pct: float | None
    return_7d_pct: float | None
    rsi: float | None
    atr_pct: float | None
    volume_zscore: float | None
    return_24h_zscore: float | None
    anomalies: list[str]
    sparkline: list[float]


class ComparePointOut(BaseModel):
    time_ms: int
    value: float


class CompareSeriesOut(BaseModel):
    symbol: str
    points: list[ComparePointOut]


class CompareOut(BaseModel):
    interval: str
    from_ms: int
    to_ms: int
    series: list[CompareSeriesOut]

class BasisPointOut(BaseModel):
    time_ms: int
    bps: float
    ratio: float
    close_a: float
    close_b: float


class BasisSummaryOut(BaseModel):
    current_bps: float | None
    mean_bps: float | None
    std_bps: float | None
    min_bps: float | None
    max_bps: float | None
    current_ratio: float | None


class BasisOut(BaseModel):
    symbol_a: str
    symbol_b: str
    interval: str
    from_ms: int
    to_ms: int
    points: list[BasisPointOut]
    summary: BasisSummaryOut


class MomentumRowOut(BaseModel):
    symbol: str
    return_1h_pct: float | None
    return_24h_pct: float | None
    return_7d_pct: float | None
    score: float | None
    rank: int | None
    horizons: list[str]
    bars: int
    latest_close: float
    latest_time_ms: int


class MomentumRotationOut(BaseModel):
    interval: str
    from_ms: int
    to_ms: int
    rows: list[MomentumRowOut]


class BreakoutRowOut(BaseModel):
    symbol: str
    direction: str
    close: float
    level: float | None
    magnitude_pct: float | None
    lookback: int
    bars: int
    latest_time_ms: int | None


class BreakoutReportOut(BaseModel):
    interval: str
    lookback: int
    from_ms: int
    to_ms: int
    rows: list[BreakoutRowOut]

class BreadthMoverOut(BaseModel):
    symbol: str
    return_pct: float
    close: float
    volume: float


class MarketBreadthOut(BaseModel):
    interval: str
    lookback_days: int
    from_ms: int
    to_ms: int
    symbols_evaluated: int
    advancers: int
    decliners: int
    unchanged: int
    avg_return_pct: float | None
    total_volume: float
    top_gainer: BreadthMoverOut | None
    top_loser: BreadthMoverOut | None


class PositionSizingIn(BaseModel):
    symbol: str = Field(min_length=1)
    interval: str = "1h"
    equity: float = Field(gt=0)
    risk_pct: float = Field(default=1.0, gt=0, le=100)
    atr_period: int = Field(default=14, ge=1, le=100)
    atr_multiple: float = Field(default=2.0, ge=0.1, le=10)
    stop_pct: float | None = Field(default=None, gt=0, le=50)
    max_notional_pct: float | None = Field(default=None, gt=0, le=100)
    side: str = "long"


class SizingTargetOut(BaseModel):
    r_multiple: float
    price: float


class PositionSizingOut(BaseModel):
    symbol: str
    interval: str
    side: str
    latest_close: float
    latest_time_ms: int
    atr: float | None
    stop_source: str
    stop_distance: float
    stop_distance_pct: float
    stop_price: float
    equity: float
    risk_pct: float
    requested_risk: float
    risk_amount: float
    quantity: float
    notional: float
    capped: bool
    targets: list[SizingTargetOut]


class LeaderboardRowOut(BaseModel):
    symbol: str
    close: float
    return_pct: float | None
    volume: float


class LeaderboardOut(BaseModel):
    interval: str
    lookback_days: int
    direction: str
    from_ms: int
    to_ms: int
    rows: list[LeaderboardRowOut]


class TickerRowOut(BaseModel):
    symbol: str
    last: float
    change_pct: float | None
    high: float
    low: float
    volume: float
    buy_volume: float


class TickerOut(BaseModel):
    interval: str
    window_hours: int
    from_ms: int
    to_ms: int
    rows: list[TickerRowOut]


class VolumeLeaderRowOut(BaseModel):
    symbol: str
    close: float
    volume: float
    buy_volume: float
    change_pct: float | None


class VolumeLeadersOut(BaseModel):
    interval: str
    lookback_days: int
    from_ms: int
    to_ms: int
    rows: list[VolumeLeaderRowOut]


class SentimentComponentOut(BaseModel):
    key: str
    label: str
    score: float | None
    weight: float
    value: float | None


class SentimentPointOut(BaseModel):
    ts_ms: int
    score: float
    label: str


class SentimentSymbolRowOut(BaseModel):
    symbol: str
    close: float
    return_pct: float | None
    volatility_pct: float | None
    buy_ratio: float | None


class SentimentOut(BaseModel):
    interval: str
    lookback_days: int
    from_ms: int
    to_ms: int
    available: bool
    score: float | None
    label: str
    components: list[SentimentComponentOut]
    history: list[SentimentPointOut]
    symbols_evaluated: int
    rows: list[SentimentSymbolRowOut]


class DcaSimulatorIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    interval: str = "1h"
    lookback_days: int = Field(default=30, ge=1, le=365)
    investment_usd: float = Field(gt=0, le=1_000_000_000_000)
    every_bars: int = Field(default=24, ge=1, le=1000)
    max_contributions: int = Field(default=500, ge=1, le=500)
    fee_bps: float = Field(default=0.0, ge=0, le=100)
    to_ms: int | None = None


class DcaBuyOut(BaseModel):
    index: int
    ts_ms: int
    price: float
    investment_usd: float
    fee_usd: float
    units: float
    cumulative_units: float
    cumulative_invested_usd: float


class DcaCurvePointOut(BaseModel):
    ts_ms: int
    invested_usd: float
    value_usd: float


class DcaLumpSumOut(BaseModel):
    invested_usd: float
    fee_usd: float
    units: float
    entry_price: float
    average_cost: float
    final_value_usd: float
    return_usd: float
    return_pct: float


class DcaSimulatorOut(BaseModel):
    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    investment_usd: float
    every_bars: int
    fee_bps: float
    contributions: int
    total_invested_usd: float
    total_fees_usd: float
    units: float
    average_cost: float
    final_price: float
    final_ts_ms: int
    final_value_usd: float
    return_usd: float
    return_pct: float
    lump_sum: DcaLumpSumOut
    buys: list[DcaBuyOut]
    curve: list[DcaCurvePointOut]


class ScreenerOut(BaseModel):
    """A screener snapshot; rows are ranked by 24-hour return, strongest first."""

    interval: str
    sigma: float
    from_ms: int
    to_ms: int
    rows: list[ScreenerRowOut]


class VolumeBinOut(BaseModel):
    """One price bucket of a volume profile."""

    price_low: float
    price_high: float
    volume: float
    buy_volume: float
    sell_volume: float


class VolumeProfileOut(BaseModel):
    """A price-volume histogram with its point of control and value area."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bins: list[VolumeBinOut]
    # Midpoint of the busiest bin; null when the window traded no volume.
    poc: float | None
    value_area_low: float | None
    value_area_high: float | None
    total_volume: float
    buy_volume: float
    sell_volume: float


class SymbolsOut(BaseModel):
    symbols: list[str]


class LevelOut(BaseModel):
    """One clustered support or resistance price."""

    price: float
    # "support" at or below the latest close, "resistance" above it.
    kind: str
    touches: int
    last_touch_ms: int


class LevelsOut(BaseModel):
    """Swing-pivot levels for one candle window."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    close: float
    pivot_count: int
    levels: list[LevelOut]


class AnchoredVwapPointOut(BaseModel):
    """One bar of the anchored VWAP series."""

    open_time_ms: int
    vwap: float
    # One entry per band, narrowest first.
    upper: list[float]
    lower: list[float]
    cumulative_volume: float


class AnchoredVwapOut(BaseModel):
    """Anchored VWAP and its standard-deviation bands for one window."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    anchor_ms: int
    bands: int
    points: list[AnchoredVwapPointOut]


class DrawdownEpisodeOut(BaseModel):
    """One fall from a peak to a trough and, if recovered, back."""

    peak_ms: int
    trough_ms: int
    drawdown_pct: float
    recovery_ms: int | None


class RiskOut(BaseModel):
    """Return, dispersion, tail, and drawdown summary for one window."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    first_close: float | None
    last_close: float | None
    total_return_pct: float | None
    annualized_volatility_pct: float | None
    sharpe: float | None
    sortino: float | None
    max_drawdown_pct: float
    current_drawdown_pct: float
    var_95_pct: float | None
    expected_shortfall_95_pct: float | None
    win_rate_pct: float | None
    best_bar_pct: float | None
    worst_bar_pct: float | None
    drawdowns: list[DrawdownEpisodeOut]


class CandlePatternOut(BaseModel):
    """One detected pattern on one bar."""

    open_time_ms: int
    pattern: str
    # "bullish", "bearish", or "neutral".
    direction: str
    price: float


class PatternsOut(BaseModel):
    """Candlestick patterns for one candle window."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    patterns: list[CandlePatternOut]


class SeasonBucketOut(BaseModel):
    """One pooled hour or weekday summary."""

    key: int
    samples: int
    mean_return_pct: float | None
    median_return_pct: float | None
    hit_rate_pct: float | None


class SeasonCellOut(BaseModel):
    """One weekday-hour intersection."""

    weekday: int
    hour: int
    samples: int
    mean_return_pct: float | None
    median_return_pct: float | None
    hit_rate_pct: float | None


class SeasonalityOut(BaseModel):
    """The 7x24 return grid plus pooled summaries and the extremes."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    returns: int
    hours: list[SeasonBucketOut]
    weekdays: list[SeasonBucketOut]
    cells: list[SeasonCellOut]
    best_cell: SeasonCellOut | None
    worst_cell: SeasonCellOut | None


class CorrelationPairOut(BaseModel):
    """One pair of the correlation matrix, upper triangle only."""

    a: str
    b: str
    # Pearson correlation of aligned log returns; null with too little overlap
    # or a flat price series.
    correlation: float | None
    overlap: int


class RelativeStrengthOut(BaseModel):
    """A symbol's window return against the benchmark, in percentage points."""

    symbol: str
    return_pct: float | None
    benchmark_return_pct: float | None
    excess_pct: float | None


class CorrelationOut(BaseModel):
    interval: str
    from_ms: int
    to_ms: int
    benchmark: str
    min_bars: int
    symbols: list[str]
    pairs: list[CorrelationPairOut]
    relative_strength: list[RelativeStrengthOut]
    # Groups of symbols joined by pairs at or above CLUSTER_THRESHOLD; every
    # symbol appears in exactly one group, singletons included.
    clusters: list[list[str]]


class AssetSearchCoinOut(BaseModel):
    id: str
    name: str
    symbol: str
    market_cap_rank: int | None = None
    pairs: list[str]


class AssetSearchOut(BaseModel):
    coins: list[AssetSearchCoinOut]


class MarketPairOut(BaseModel):
    symbol: str
    base_symbol: str
    quote_symbol: str
    exchanges: list[str]


class MarketPairCoinOut(BaseModel):
    id: str
    name: str
    symbol: str
    market_cap_rank: int | None = None
    pairs: list[MarketPairOut]


class MarketPairSearchOut(BaseModel):
    coins: list[MarketPairCoinOut]


class SymbolSummaryOut(BaseModel):
    symbol: str
    first_open_time_ms: int
    last_open_time_ms: int
    candle_count: int
    intervals: list[str]


class SymbolSearchOut(BaseModel):
    symbols: list[SymbolSummaryOut]


class MtfIntervalOut(BaseModel):
    """One timeframe's trend and momentum reading."""

    interval: str
    bars: int
    close: float
    ema_fast: float
    ema_slow: float
    rsi: float
    atr_pct: float
    trend: str
    momentum: str
    score: float


class MtfConsensusOut(BaseModel):
    """The duration-weighted mean of the interval scores."""

    score: float
    label: str
    aligned: int
    total: int


class MtfAlignmentOut(BaseModel):
    symbol: str
    bars: int
    intervals: list[MtfIntervalOut]
    consensus: MtfConsensusOut


class DataQualityRowOut(BaseModel):
    """One symbol's grid check."""

    symbol: str
    bars: int
    expected_bars: int
    missing_bars: int
    gap_count: int
    max_gap_ms: int
    duplicates: int
    off_grid: int
    zero_volume: int
    coverage_pct: float
    stale: bool
    stale_after_ms: int
    status: str


class DataQualityOut(BaseModel):
    interval: str
    from_ms: int
    to_ms: int
    step_ms: int
    symbols: int
    healthy: int
    degraded: int
    stale: int
    empty: int
    total_bars: int
    total_missing: int
    rows: list[DataQualityRowOut]
    worst: list[DataQualityRowOut]


class DivergenceRowOut(BaseModel):
    """One symbol's newest divergence in the radar."""

    symbol: str
    kind: str
    direction: str
    time_ms: int
    price: float
    rsi: float
    price_delta: float
    rsi_delta: float
    strength: float
    bars_ago: int


class DivergenceRadarOut(BaseModel):
    interval: str
    from_ms: int
    to_ms: int
    scanned: int
    bullish: int
    bearish: int
    rows: list[DivergenceRowOut]


class RegimeSegmentOut(BaseModel):
    """One uninterrupted run of a regime."""

    regime: str
    start_ms: int
    end_ms: int
    bars: int
    change_pct: float


class RegimeCountOut(BaseModel):
    """How much of the timeline one regime occupied."""

    regime: str
    bars: int
    share_pct: float
    avg_segment_bars: float


class RegimeOut(BaseModel):
    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    window: int
    efficiency: float
    current: str | None
    current_segment: RegimeSegmentOut | None
    segments: list[RegimeSegmentOut]
    distribution: list[RegimeCountOut]


class FairValueGapOut(BaseModel):
    """One three-candle imbalance and how much later price consumed it."""

    kind: str
    top: float
    bottom: float
    open_time_ms: int
    filled_pct: float
    mitigated: bool
    filled: bool
    mitigated_at_ms: int | None


class OrderBlockOut(BaseModel):
    """The last opposite candle before a displacement and its state."""

    kind: str
    top: float
    bottom: float
    open_time_ms: int
    mitigated: bool
    invalidated: bool
    mitigated_at_ms: int | None


class SmcOut(BaseModel):
    """Fair value gaps, order blocks, and the nearest live gap each side."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    close: float
    fvgs: list[FairValueGapOut]
    order_blocks: list[OrderBlockOut]
    nearest_gap_above: FairValueGapOut | None
    nearest_gap_below: FairValueGapOut | None


class FibLevelOut(BaseModel):
    """One rung of the retracement/extension ladder."""

    ratio: float
    label: str
    price: float
    kind: str


class FibLegOut(BaseModel):
    """The active swing the ladder is anchored to."""

    direction: str
    origin_ms: int
    end_ms: int
    low: float
    high: float
    change_pct: float


class FibonacciOut(BaseModel):
    """The ladder plus where the latest close sits in it."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    close: float
    leg: FibLegOut | None
    levels: list[FibLevelOut]
    current_zone: str | None
    retracement_pct: float | None
    nearest_level: FibLevelOut | None
    distance_pct: float | None


class SessionStatsOut(BaseModel):
    """One UTC session window over the candle series."""

    key: str
    label: str
    start_hour: int
    end_hour: int
    bars: int
    volume: float
    volume_share_pct: float
    mean_return_pct: float | None
    volatility_pct: float | None
    high: float | None
    low: float | None
    range_pct: float | None
    vwap: float | None
    hit_rate_pct: float | None


class SessionsOut(BaseModel):
    """All sessions plus the totals and the extremes."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    returns: int
    total_volume: float
    sessions: list[SessionStatsOut]
    best: SessionStatsOut | None
    worst: SessionStatsOut | None


class MonteCarloStepOut(BaseModel):
    """Percentiles across paths at one forward step."""

    step: int
    p5: float
    p25: float
    p50: float
    p75: float
    p95: float


class MonteCarloTerrminalOut(BaseModel):
    """The final-step distribution and its probabilities."""

    p5: float
    p25: float
    p50: float
    p75: float
    p95: float
    prob_gain_pct: float
    prob_gain_5_pct: float
    prob_loss_5_pct: float
    median_max_drawdown_pct: float


class MonteCarloOut(BaseModel):
    """The forward cone and the evidence behind it."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    start_price: float
    returns_sampled: int
    horizon: int
    paths: int
    seed: int
    steps: list[MonteCarloStepOut]
    terminal: MonteCarloTerrminalOut | None


class PatternHorizonOut(BaseModel):
    """One pattern's forward performance at one horizon."""

    horizon: int
    samples: int
    mean_return_pct: float | None
    edge_pct: float | None
    win_rate_pct: float | None


class PatternEdgeOut(BaseModel):
    """One pattern's hits and per-horizon statistics."""

    pattern: str
    direction: str
    hits: int
    horizons: list[PatternHorizonOut]


class PatternStatsOut(BaseModel):
    """Every detected pattern, ranked by its 3-bar edge."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    hits: int
    horizons: list[int]
    rows: list[PatternEdgeOut]


class HurstPointOut(BaseModel):
    """One lag's mean rescaled range."""

    lag: int
    chunks: int
    mean_rs: float


class HurstOut(BaseModel):
    """The Hurst estimate, its label, and the points it was fitted from."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    returns: int
    min_lag: int
    max_lag: int
    hurst: float | None
    classification: str
    r_squared: float | None
    points: list[HurstPointOut]


class SpreadPointOut(BaseModel):
    """One bar's high-low spread estimate."""

    open_time_ms: int
    corwin_schultz_bps: float


class LiquidityOut(BaseModel):
    """Spread distribution, the Roll estimate, and the grade it implies."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    samples: int
    mean_bps: float | None
    median_bps: float | None
    p25_bps: float | None
    p75_bps: float | None
    roll_bps: float | None
    grade: str
    points: list[SpreadPointOut]


class ConeRowOut(BaseModel):
    """One horizon's volatility distribution and current rank."""

    horizon: int
    samples: int
    current_vol_pct: float | None
    percentile: float | None
    min_vol_pct: float | None
    median_vol_pct: float | None
    max_vol_pct: float | None
    expected_move_pct: float | None
    label: str


class VolatilityConeOut(BaseModel):
    """Every requested horizon with its rank and expected move."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    returns: int
    horizons: list[int]
    rows: list[ConeRowOut]


class TransformedBarOut(BaseModel):
    """One output bar of an alternative chart form."""

    open_time_ms: int
    open: float
    high: float
    low: float
    close: float
    direction: str | None


class ChartTypesOut(BaseModel):
    """The transformed series plus the parameters it was built with."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    kind: str
    source_bars: int
    output_bars: int
    truncated: bool
    brick_size: float | None
    reversal_size: float | None
    bars: list[TransformedBarOut]


class CascadeEventOut(BaseModel):
    """One clustered liquidation flush and what happened after it."""

    direction: str
    start_ms: int
    end_ms: int
    bars: int
    volume: float
    max_wick_pct: float
    low: float
    high: float
    follow_through_pct: float | None


class CascadesOut(BaseModel):
    """Every event in the window with the thresholds that produced them."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    wick_body_ratio: float
    wick_atr: float
    volume_mult: float
    follow_bars: int
    long_events: int
    short_events: int
    events: list[CascadeEventOut]


class LagCorrelationOut(BaseModel):
    """Correlation at one lag; positive lag means the first symbol leads."""

    lag: int
    correlation: float
    pairs: int


class ImbalancePointOut(BaseModel):
    """One valid depth snapshot summarized."""

    ts_ms: int
    imbalance: float
    spread_bps: float
    mid: float
    best_bid_size: float
    best_ask_size: float


class BookImbalanceOut(BaseModel):
    """The window's pressure summary with each contributing snapshot."""

    symbol: str
    snapshots: int
    skipped: int
    sources: list[str]
    mean_imbalance: float
    median_imbalance: float
    latest_imbalance: float
    trend: float
    pressure: str
    mean_spread_bps: float
    latest_spread_bps: float
    mid_drift_bps: float
    best_bid_size: float
    best_ask_size: float
    points: list[ImbalancePointOut]


class LeadLagOut(BaseModel):
    """The full lag profile and its strongest entry."""

    symbol: str
    symbol_b: str
    interval: str
    from_ms: int
    to_ms: int
    returns: int
    skipped: int
    max_lag: int
    best_lag: int
    best_corr: float
    zero_lag_corr: float
    direction: str
    profile: list[LagCorrelationOut]


class CointegrationOut(BaseModel):
    """The pair fit and the trading signal it implies."""

    symbol: str
    symbol_b: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    skipped: int
    hedge_ratio: float
    intercept: float
    adf_stat: float
    adf_critical_5: float
    adf_critical_10: float
    stationary: bool
    half_life: float | None
    spread_mean: float
    spread_std: float
    z_score: float
    signal: str


class GarchOut(BaseModel):
    """The fitted GARCH(1,1) model with its annualized forecast path."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    returns: int
    horizon: int
    omega: float
    alpha: float
    beta: float
    persistence: float
    log_likelihood: float
    long_run_vol: float
    latest_vol: float
    realized_vol: float
    forecast: list[float]
    terminal_vol: float


class VpinBucketOut(BaseModel):
    """One equal-volume bucket and the flow it contained."""

    index: int
    buy_volume: float
    sell_volume: float
    imbalance: float


class VpinOut(BaseModel):
    """The window's volume-bucketed toxicity read with every bucket."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    buckets: int
    bucket_volume: float
    volume: float
    buy_share: float
    mean_vpin: float
    latest_vpin: float
    max_vpin: float
    toxicity: str
    points: list[VpinBucketOut]


class ImpactPointOut(BaseModel):
    """One bar's return paired with its normalized signed flow."""

    open_time_ms: int
    return_bps: float
    flow: float


class KyleLambdaOut(BaseModel):
    """The flow-impact regression with its fit quality and label."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    returns: int
    skipped: int
    mean_volume: float
    buy_share: float
    lambda_bps: float
    intercept_bps: float
    stderr: float
    t_stat: float
    r_squared: float
    impact_1sigma_bps: float
    impact_label: str
    points: list[ImpactPointOut]


class HalfLifePointOut(BaseModel):
    """One close's stretch against the fitted process."""

    open_time_ms: int
    z_score: float


class HalfLifeOut(BaseModel):
    """The OU fit: reversion speed, stretch, and the band it implies."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    prices: int
    skipped: int
    phi: float
    theta: float
    half_life: float | None
    long_run_price: float
    sigma: float
    stationary_sigma: float
    z_score: float
    band_lower: float
    band_upper: float
    label: str
    points: list[HalfLifePointOut]


class PatternShareOut(BaseModel):
    """One ordinal pattern and how often it occurred."""

    pattern: str
    count: int
    share: float


class EntropyOut(BaseModel):
    """The ordinal-pattern entropy gauge with its distribution."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    order: int
    windows: int
    skipped: int
    ties: int
    entropy: float
    max_entropy: float
    normalized: float
    predictability: float
    effective_patterns: float
    dominant_pattern: str
    dominant_share: float
    distribution: list[PatternShareOut]


class RegimeStateOut(BaseModel):
    """One regime's persistence, duration, and outgoing probabilities."""

    state: str
    observations: int
    transitions: int
    persistence: float
    expected_duration: float | None
    stationary: float
    next_down: float
    next_flat: float
    next_up: float


class MarkovRegimeOut(BaseModel):
    """The regime transition chain with its stationary distribution."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    returns: int
    threshold_bps: float
    switching_rate: float
    current_state: str
    next_state: str
    next_state_probability: float
    counts: list[list[int]]
    states: list[RegimeStateOut]


class KalmanPointOut(BaseModel):
    """One filtered bar: state estimate, uncertainty, and its label."""

    open_time_ms: int
    level: float
    slope: float
    sigma: float
    trend: str


class KalmanOut(BaseModel):
    """The filtered window with the parameters that produced it."""

    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    responsiveness: float
    measurement_std: float
    process_noise: float
    final_level: float
    final_slope: float
    final_slope_pct: float
    slope_std: float
    trend: str
    up_bars: int
    down_bars: int
    flat_bars: int
    points: list[KalmanPointOut]


class PaSwingOut(BaseModel):
    kind: str
    price: float
    open_time_ms: int
    confirmed_at_ms: int
    label: str | None


class PaConfluenceOut(BaseModel):
    source: str
    detail: str
    distance_pct: float
    direction: str


class PaStructureEventOut(BaseModel):
    kind: str
    direction: str
    level: float
    swing_time_ms: int
    open_time_ms: int
    close: float
    confluence: list[PaConfluenceOut]


class PaStructureOut(BaseModel):
    trend: str
    bias: str
    swings: list[PaSwingOut]
    events: list[PaStructureEventOut]


class PaPatternPointOut(BaseModel):
    open_time_ms: int
    price: float


class PaChartPatternOut(BaseModel):
    name: str
    family: str
    direction: str
    status: str
    points: list[PaPatternPointOut]
    trigger: float | None
    invalidation: float | None
    target: float | None
    breakout_ms: int | None
    touches: int
    confluence: list[PaConfluenceOut]


class PaTrendlineOut(BaseModel):
    kind: str
    slope_per_bar: float
    start_ms: int
    end_ms: int
    points: list[PaPatternPointOut]
    touches: int
    broken: bool
    broken_at_ms: int | None
    channel_offset: float | None
    channel_points: list[PaPatternPointOut]


class PaMtfIntervalOut(BaseModel):
    interval: str
    bars: int
    trend: str
    last_event: str | None
    bias: str
    score: float


class PaMtfConsensusOut(BaseModel):
    score: float
    label: str
    aligned: int
    total: int


class PaMtfOut(BaseModel):
    intervals: list[PaMtfIntervalOut]
    consensus: PaMtfConsensusOut
    conflicts: list[str]


class PriceActionOut(BaseModel):
    symbol: str
    interval: str
    from_ms: int
    to_ms: int
    bars: int
    close: float
    structure: PaStructureOut
    patterns: list[PaChartPatternOut]
    trendlines: list[PaTrendlineOut]
    mtf: PaMtfOut


class PortfolioHoldingIn(BaseModel):
    """One holding to value; the same shape the command side stores."""

    symbol: str
    side: str = "long"
    quantity: float
    average_cost: float


class PortfolioValuationRequest(BaseModel):
    positions: list[PortfolioHoldingIn]
    interval: str = "1m"


class PortfolioPositionValuationOut(BaseModel):
    symbol: str
    side: str
    quantity: float
    average_cost: float
    price: float
    market_value: float
    cost_basis: float
    unrealized_pnl: float
    unrealized_pnl_pct: float
    allocation_pct: float


class PortfolioValuationOut(BaseModel):
    as_of_ms: int
    positions: list[PortfolioPositionValuationOut]
    total_market_value: float
    total_cost_basis: float
    total_unrealized_pnl: float
    missing_symbols: list[str]


class PortfolioRiskRequest(BaseModel):
    """Holdings to score, with the benchmark and window to score them over."""

    positions: list[PortfolioHoldingIn]
    benchmark: str = "BTCUSDT"
    interval: str = "1m"
    lookback: int = 120


class RebalancePositionIn(BaseModel):
    symbol: str = Field(min_length=1)
    side: str = Field(default="long")
    quantity: float = Field(gt=0)
    price: float = Field(gt=0)


class RebalanceTargetIn(BaseModel):
    symbol: str = Field(min_length=1)
    weight: float = Field(ge=0)


class RebalanceIn(BaseModel):
    positions: list[RebalancePositionIn] = Field(min_length=1)
    targets: list[RebalanceTargetIn] | None = None
    mode: str = Field(default="equal_weight")


class RebalanceRowOut(BaseModel):
    symbol: str
    side: str
    quantity: float
    price: float
    value: float
    current_weight: float
    target_weight: float
    delta_value: float
    delta_quantity: float
    action: str


class RebalanceOut(BaseModel):
    total_value: float
    rows: list[RebalanceRowOut]

class PortfolioDriftPositionIn(BaseModel):
    symbol: str = Field(min_length=1)
    side: str = Field(default="long")
    quantity: float = Field(gt=0)
    price: float = Field(gt=0)

class PortfolioDriftTargetIn(BaseModel):
    symbol: str = Field(min_length=1)
    weight: float = Field(ge=0)

class PortfolioDriftIn(BaseModel):
    positions: list[PortfolioDriftPositionIn] = Field(min_length=1, max_length=100)
    targets: list[PortfolioDriftTargetIn] | None = None
    mode: str = Field(default="equal_weight")

class PortfolioDriftRowOut(BaseModel):
    symbol: str
    side: str
    value: float
    current_weight: float
    target_weight: float
    drift_pct: float

class PortfolioDriftOut(BaseModel):
    total_value: float
    max_abs_drift_pct: float
    rows: list[PortfolioDriftRowOut]


class PortfolioRiskOut(BaseModel):
    as_of_ms: int
    bars: int
    holdings: int
    top_holding_pct: float
    hhi: float
    var_95_pct: float
    var_95: float
    beta: float | None
    benchmark: str
    missing_symbols: list[str]


class PortfolioStressRequest(BaseModel):
    """Holdings to stress, with a market-wide shock and optional per-symbol overrides."""

    positions: list[PortfolioHoldingIn]
    benchmark: str = "BTCUSDT"
    interval: str = "1m"
    benchmark_shock_pct: float | None = None
    shocks: dict[str, float] = Field(default_factory=dict)


class StressPositionOut(BaseModel):
    symbol: str
    side: str
    quantity: float
    base_price: float
    shocked_price: float
    base_value: float
    shocked_value: float
    pnl: float
    base_weight_pct: float
    shocked_weight_pct: float


class PortfolioStressOut(BaseModel):
    as_of_ms: int
    benchmark: str
    benchmark_shock_pct: float | None
    positions: list[StressPositionOut]
    base_market_value: float
    stressed_market_value: float
    pnl: float
    pnl_pct: float
    missing_symbols: list[str]


class AnomalyOut(BaseModel):
    """One ranked anomaly: what kind, when, and how many sigma out."""

    symbol: str
    kind: str
    open_time_ms: int
    price: float
    value: float
    mean: float
    stddev: float
    score: float
    severity: str
