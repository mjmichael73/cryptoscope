import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MarketData from './MarketData';

const { listSymbols, getCandles, getIndicators, getLargePrints, getDepth, getOrderFlow, getLevels, getAnchoredVwap, getPatterns, getPriceAction, getRisk, getSeasonality, getMtfAlignment, getRegime, getJournalInsights, getVolumeProfile, getSmc, getFibonacci, getSessions, getMonteCarlo, getHurst, getLiquidity, getVolatilityCone, getChartTypes, getCascades, getKalman, getGarch, getVpin, getKyleLambda, getHalfLife, getEntropy, getMarkovRegime, getCointegration, getLeadLag, getBookImbalance, getLiquidations, getLiquidationHeatmap, listChartWorkspaces, createChartWorkspace, deleteChartWorkspace, listChartNotes, createChartNote, deleteChartNote, listDerivatives, listTriggerMarkers } = vi.hoisted(() => ({
  listSymbols: vi.fn(),
  listTriggerMarkers: vi.fn(),
  getCandles: vi.fn(),
  getIndicators: vi.fn(),
  getLargePrints: vi.fn(),
  getDepth: vi.fn(),
  getLiquidations: vi.fn(),
  getLiquidationHeatmap: vi.fn(),
  getOrderFlow: vi.fn(),
  getLevels: vi.fn(),
  getAnchoredVwap: vi.fn(),
  getPatterns: vi.fn(),
  getPriceAction: vi.fn(),
  getRisk: vi.fn(),
  getSeasonality: vi.fn(),
  getMtfAlignment: vi.fn(),
  getRegime: vi.fn(),
  listDerivatives: vi.fn(),
  getJournalInsights: vi.fn(),
  getVolumeProfile: vi.fn(),
  getSmc: vi.fn(),
  getFibonacci: vi.fn(),
  getSessions: vi.fn(),
  getMonteCarlo: vi.fn(),
  getHurst: vi.fn(),
  getLiquidity: vi.fn(),
  getVolatilityCone: vi.fn(),
  getChartTypes: vi.fn(),
  getCascades: vi.fn(),
  getKalman: vi.fn(),
  getGarch: vi.fn(),
  getVpin: vi.fn(),
  getKyleLambda: vi.fn(),
  getHalfLife: vi.fn(),
  getEntropy: vi.fn(),
  getMarkovRegime: vi.fn(),
  getCointegration: vi.fn(),
  getLeadLag: vi.fn(),
  getBookImbalance: vi.fn(),
  listChartWorkspaces: vi.fn(),
  createChartWorkspace: vi.fn(),
  deleteChartWorkspace: vi.fn(),
  listChartNotes: vi.fn(),
  createChartNote: vi.fn(),
  deleteChartNote: vi.fn(),
}));

vi.mock('../api/client', () => ({
  client: { listSymbols, getCandles, getIndicators, getLargePrints, getDepth, getOrderFlow, getLevels, getAnchoredVwap, getPatterns, getPriceAction, getRisk, getSeasonality, getMtfAlignment, getRegime, getJournalInsights, getVolumeProfile, getSmc, getFibonacci, getSessions, getMonteCarlo, getHurst, getLiquidity, getVolatilityCone, getChartTypes, getCascades, getKalman, getGarch, getVpin, getKyleLambda, getHalfLife, getEntropy, getMarkovRegime, getCointegration, getLeadLag, getBookImbalance, getLiquidations, getLiquidationHeatmap, listChartWorkspaces, createChartWorkspace, deleteChartWorkspace, listChartNotes, createChartNote, deleteChartNote, listDerivatives, listTriggerMarkers },
}));

vi.mock('../hooks/useCandleStream', () => ({
  useCandleStream: () => ({ candles: [], connected: false, reconnects: 0 }),
  downloadBlob: vi.fn(),
}));

// Charts need layout measurements; record the series each one receives.
vi.mock('../components/CandleChart', () => ({
  default: ({ overlays, prints, levels, patterns, notes, paSwings, paEvents, paTrendlines, paPatterns, alertTriggers }: { overlays?: unknown[]; prints?: unknown[]; levels?: unknown[]; patterns?: unknown[]; notes?: unknown[]; paSwings?: unknown[]; paEvents?: unknown[]; paTrendlines?: unknown[]; paPatterns?: unknown[]; alertTriggers?: unknown[] }) => (
    <div
      data-testid="candle-chart"
      data-alert-triggers={String(alertTriggers?.length ?? 0)}
      data-overlays={String(overlays?.length ?? 0)}
      data-prints={String(prints?.length ?? 0)}
      data-levels={String(levels?.length ?? 0)}
      data-patterns={String(patterns?.length ?? 0)}
      data-notes={String(notes?.length ?? 0)}
      data-pa-swings={String(paSwings?.length ?? 0)}
      data-pa-events={String(paEvents?.length ?? 0)}
      data-pa-trendlines={String(paTrendlines?.length ?? 0)}
      data-pa-patterns={String(paPatterns?.length ?? 0)}
    />
  ),
}));

vi.mock('../components/IndicatorChart', () => ({
  default: ({ series }: { series: unknown[] }) => (
    <div data-testid="indicator-chart" data-series={String(series.length)} />
  ),
}));

vi.mock('../components/SpreadChart', () => ({
  default: ({
    points,
    band,
  }: {
    points: unknown[];
    band: { lower: number; upper: number } | null;
  }) => (
    <div
      data-testid="spread-chart"
      data-points={String(points.length)}
      data-band={band ? `${band.lower}/${band.upper}` : 'none'}
    />
  ),
}));

beforeEach(() => {
  listSymbols.mockReset().mockResolvedValue({ symbols: ['BTCUSDT'] });
  listTriggerMarkers.mockReset().mockResolvedValue({ symbol: 'BTCUSDT', count: 1, markers: [
    { id: 'r:1', rule_id: 'r', symbol: 'BTCUSDT', comparator: 'above', threshold: 100, current_value: 101, price: 101, triggered_at_ms: 1000, interval: '1m' },
  ] });
  getCandles.mockReset().mockResolvedValue({ candles: [] });
  getIndicators.mockReset().mockResolvedValue({ series: {} });
  getLargePrints.mockReset().mockResolvedValue({ prints: [] });
  getDepth.mockReset().mockResolvedValue({ symbol: 'BTCUSDT', snapshots: [] });
  getLiquidations.mockReset().mockResolvedValue({ symbol: 'BTCUSDT', liquidations: [] });
  getLiquidationHeatmap.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT', from_ms: 0, to_ms: 0, price_min: 0, price_max: 0,
    price_buckets: 20, time_buckets: 40, max_notional: 0, cells: [],
  });
  getLevels.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    close: 0,
    pivot_count: 0,
    levels: [],
  });
  getAnchoredVwap.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    anchor_ms: 0,
    bands: 2,
    points: [],
  });
  getPatterns.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    patterns: [],
  });
  getPriceAction.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    close: 0,
    structure: { trend: 'range', bias: 'neutral', swings: [], events: [] },
    patterns: [],
    trendlines: [],
    mtf: { intervals: [], consensus: { score: 0, label: 'mixed', aligned: 0, total: 0 }, conflicts: [] },
  });
  getSeasonality.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    returns: 0,
    hours: [],
    weekdays: [],
    cells: [],
    best_cell: null,
    worst_cell: null,
  });
  getMtfAlignment.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    bars: 200,
    intervals: [],
    consensus: { score: 0, label: 'mixed', aligned: 0, total: 0 },
  });
  getJournalInsights.mockReset().mockResolvedValue({
    total: 0,
    tagged: 0,
    untagged: 0,
    tags: [],
    symbols: [],
    hours: [],
    weekdays: [],
    avg_note_length: 0,
    shortest_note_length: 0,
    longest_note_length: 0,
    first_anchor_ms: null,
    last_anchor_ms: null,
  });
  listDerivatives.mockReset().mockResolvedValue([]);
  getRegime.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    window: 20,
    efficiency: 0.45,
    current: null,
    current_segment: null,
    segments: [],
    distribution: [],
  });
  getSmc.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    close: 0,
    fvgs: [],
    order_blocks: [],
    nearest_gap_above: null,
    nearest_gap_below: null,
  });
  getFibonacci.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    close: 0,
    leg: null,
    levels: [],
    current_zone: null,
    retracement_pct: null,
    nearest_level: null,
    distance_pct: null,
  });
  getSessions.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    returns: 0,
    total_volume: 0,
    sessions: [],
    best: null,
    worst: null,
  });
  getMonteCarlo.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    start_price: 0,
    returns_sampled: 0,
    horizon: 50,
    paths: 500,
    seed: 7,
    steps: [],
    terminal: null,
  });
  getHurst.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    returns: 0,
    min_lag: 8,
    max_lag: 64,
    hurst: null,
    classification: 'insufficient',
    r_squared: null,
    points: [],
  });
  getLiquidity.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    samples: 0,
    mean_bps: null,
    median_bps: null,
    p25_bps: null,
    p75_bps: null,
    roll_bps: null,
    grade: 'unknown',
    points: [],
  });
  getVolatilityCone.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    returns: 0,
    horizons: [5, 10, 20, 40],
    rows: [],
  });
  getChartTypes.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    kind: 'heikin-ashi',
    source_bars: 0,
    output_bars: 0,
    truncated: false,
    brick_size: null,
    reversal_size: null,
    bars: [],
  });
  getBookImbalance.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    snapshots: 0,
    skipped: 0,
    sources: [],
    mean_imbalance: 0,
    median_imbalance: 0,
    latest_imbalance: 0,
    trend: 0,
    pressure: 'balanced',
    mean_spread_bps: 0,
    latest_spread_bps: 0,
    mid_drift_bps: 0,
    best_bid_size: 0,
    best_ask_size: 0,
    points: [],
  });
  getLeadLag.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    symbol_b: 'ETHUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    returns: 0,
    skipped: 0,
    max_lag: 10,
    best_lag: 0,
    best_corr: 0,
    zero_lag_corr: 0,
    direction: 'synchronous',
    profile: [],
  });
  getCointegration.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    symbol_b: 'ETHUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    skipped: 0,
    hedge_ratio: 0,
    intercept: 0,
    adf_stat: 0,
    adf_critical_5: -3.34,
    adf_critical_10: -3.04,
    stationary: false,
    half_life: null,
    spread_mean: 0,
    spread_std: 0,
    z_score: 0,
    signal: 'neutral',
  });
  getGarch.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    returns: 0,
    horizon: 10,
    omega: 0,
    alpha: 0,
    beta: 0,
    persistence: 0,
    log_likelihood: 0,
    long_run_vol: 0,
    latest_vol: 0,
    realized_vol: 0,
    forecast: [],
    terminal_vol: 0,
  });
  getVpin.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    buckets: 0,
    bucket_volume: 0,
    volume: 0,
    buy_share: 0,
    mean_vpin: 0,
    latest_vpin: 0,
    max_vpin: 0,
    toxicity: 'calm',
    points: [],
  });
  getKyleLambda.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    returns: 0,
    skipped: 0,
    mean_volume: 0,
    buy_share: 0,
    lambda_bps: 0,
    intercept_bps: 0,
    stderr: 0,
    t_stat: 0,
    r_squared: 0,
    impact_1sigma_bps: 0,
    impact_label: 'noise-dominated',
    points: [],
  });
  getHalfLife.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    prices: 0,
    skipped: 0,
    phi: 0,
    theta: 0,
    half_life: null,
    long_run_price: 0,
    sigma: 0,
    stationary_sigma: 0,
    z_score: 0,
    band_lower: 0,
    band_upper: 0,
    label: 'random_walk',
    points: [],
  });
  getEntropy.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    order: 3,
    windows: 0,
    skipped: 0,
    ties: 0,
    entropy: 0,
    max_entropy: 0,
    normalized: 0,
    predictability: 0,
    effective_patterns: 0,
    dominant_pattern: '',
    dominant_share: 0,
    distribution: [],
  });
  getMarkovRegime.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    returns: 0,
    threshold_bps: 0,
    switching_rate: 0,
    current_state: 'flat',
    next_state: 'flat',
    next_state_probability: 0,
    counts: [],
    states: [],
  });
  getKalman.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    responsiveness: 1,
    measurement_std: 0,
    process_noise: 0,
    final_level: 0,
    final_slope: 0,
    final_slope_pct: 0,
    slope_std: 0,
    trend: 'flat',
    up_bars: 0,
    down_bars: 0,
    flat_bars: 0,
    points: [],
  });
  getCascades.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    wick_body_ratio: 2,
    wick_atr: 1.5,
    volume_mult: 2,
    follow_bars: 5,
    long_events: 0,
    short_events: 0,
    events: [],
  });
  getRisk.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bars: 0,
    first_close: null,
    last_close: null,
    total_return_pct: null,
    annualized_volatility_pct: null,
    sharpe: null,
    sortino: null,
    max_drawdown_pct: 0,
    current_drawdown_pct: 0,
    var_95_pct: null,
    expected_shortfall_95_pct: null,
    win_rate_pct: null,
    best_bar_pct: null,
    worst_bar_pct: null,
    drawdowns: [],
  });
  getVolumeProfile.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    interval: '1m',
    from_ms: 0,
    to_ms: 0,
    bins: [],
    poc: null,
    value_area_low: null,
    value_area_high: null,
    total_volume: 0,
    buy_volume: 0,
    sell_volume: 0,
  });
  listChartWorkspaces.mockReset().mockResolvedValue([]);
  createChartWorkspace.mockReset().mockResolvedValue({ id: 'ws-new' });
  deleteChartWorkspace.mockReset().mockResolvedValue(undefined);
  listChartNotes.mockReset().mockResolvedValue([]);
  createChartNote.mockReset().mockResolvedValue({ id: 'note-new' });
  deleteChartNote.mockReset().mockResolvedValue(undefined);
  getOrderFlow.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT',
    total_delta: 0,
    buy_volume: 0,
    sell_volume: 0,
    bullish_divergences: 0,
    bearish_divergences: 0,
    rows: [],
  });
});

describe('MarketData page', () => {
  it('fetches every indicator in a single batched request', async () => {
    render(<MarketData />);

    expect(await screen.findByText(/Indicators — BTCUSDT/)).toBeInTheDocument();
    expect(getIndicators).toHaveBeenCalledTimes(1);
    const [symbol, types, interval, period] = getIndicators.mock.calls[0];
    expect(symbol).toBe('BTCUSDT');
    expect(types).toHaveLength(20);
    expect(types).toContain('macd_histogram');
    expect(types).toContain('bb_upper');
    expect(types).toContain('cvd');
    expect(types).toContain('taker_buy_ratio');
    expect(interval).toBe('1m');
    expect(period).toBe(14);
  });

  it('draws price overlays on the candles and the rest in grouped panes', async () => {
    getIndicators.mockResolvedValue({
      series: {
        sma: [{ time_ms: 1, value: 100 }],
        ema: [{ time_ms: 1, value: 101 }],
        rsi: [{ time_ms: 1, value: 55 }],
        macd: [{ time_ms: 1, value: 1 }],
      },
    });
    render(<MarketData />);

    const candles = await screen.findByTestId('candle-chart');
    expect(candles).toHaveAttribute('data-overlays', '2');
    expect(await screen.findByText(/Momentum — BTCUSDT/)).toBeInTheDocument();
    expect(screen.getByText(/^MACD — BTCUSDT/)).toBeInTheDocument();
    expect(screen.getAllByTestId('indicator-chart')).toHaveLength(2);
  });

  it('charts the spread and its percentile band against a quote venue', async () => {
    const user = userEvent.setup();
    listSymbols.mockResolvedValue({ symbols: ['BTCUSDT', 'BTCUSD'] });
    const series = (closes: number[]) =>
      closes.map((close, index) => ({
        open_time_ms: index * 60_000,
        open: close,
        high: close,
        low: close,
        close,
        volume: 1,
      }));
    getCandles.mockImplementation((requested: string) =>
      Promise.resolve({
        candles: series(
          requested === 'BTCUSD'
            ? [100, 100, 100, 100, 100]
            : [101, 102, 103, 104, 105],
        ),
      }),
    );
    render(<MarketData />);
    await screen.findByText(/Indicators — BTCUSDT/);

    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Quote symbol' }),
      'BTCUSD',
    );

    expect(
      await screen.findByText(/Spread — BTCUSDT \/ BTCUSD/),
    ).toBeInTheDocument();
    const chart = await screen.findByTestId('spread-chart');
    expect(chart).toHaveAttribute('data-points', '5');
    expect(chart).not.toHaveAttribute('data-band', 'none');
    expect(screen.getByText('500.00 bps')).toBeInTheDocument();
    expect(getCandles).toHaveBeenCalledWith('BTCUSD', '1m');
  });

  it('marks large prints on the candle chart and can hide them', async () => {
    const user = userEvent.setup();
    getLargePrints.mockResolvedValue({
      prints: [
        { ts_ms: 1_700_000_000_000, price: 50_000, size: 4, buy: true, notional: 200_000 },
      ],
    });
    render(<MarketData />);

    const chart = await screen.findByTestId('candle-chart');
    await waitFor(() => expect(chart).toHaveAttribute('data-prints', '1'));
    expect(getLargePrints).toHaveBeenCalledWith('BTCUSDT');

    await user.click(screen.getByRole('checkbox', { name: 'Large prints' }));
    expect(chart).toHaveAttribute('data-prints', '0');
  });

  it('marks candlestick patterns on the chart and can hide them', async () => {
    const user = userEvent.setup();
    getPatterns.mockResolvedValue({
      symbol: 'BTCUSDT',
      interval: '1m',
      from_ms: 0,
      to_ms: 60_000,
      patterns: [
        { open_time_ms: 0, pattern: 'hammer', direction: 'bullish', price: 100 },
        { open_time_ms: 60_000, pattern: 'doji', direction: 'neutral', price: 101 },
      ],
    });
    render(<MarketData />);

    const chart = await screen.findByTestId('candle-chart');
    await waitFor(() => expect(chart).toHaveAttribute('data-patterns', '2'));
    expect(getPatterns).toHaveBeenCalledWith('BTCUSDT', '1m');
    expect(await screen.findByText(/hammer/)).toBeInTheDocument();

    await user.click(screen.getByRole('checkbox', { name: 'Candlestick patterns' }));
    expect(chart).toHaveAttribute('data-patterns', '0');
  });

  it('marks saved chart notes on the candle chart', async () => {
    listChartNotes.mockResolvedValue([
      {
        id: 'note-1',
        tenant_id: 'tenant-1',
        symbol: 'BTCUSDT',
        interval: '1m',
        open_time_ms: 0,
        price: 100,
        note: 'Retest held',
        tag: 'setup',
        created_at: '2026-12-15T00:00:00Z',
        updated_at: '2026-12-15T00:00:00Z',
      },
    ]);
    render(<MarketData />);

    const chart = await screen.findByTestId('candle-chart');
    await waitFor(() => expect(chart).toHaveAttribute('data-notes', '1'));
    expect(listChartNotes).toHaveBeenCalledWith('BTCUSDT', '1m');
    expect(await screen.findByText('Retest held')).toBeInTheDocument();
  });

  it('draws support and resistance levels on the candle chart', async () => {
    getLevels.mockResolvedValue({
      symbol: 'BTCUSDT',
      interval: '1m',
      from_ms: 0,
      to_ms: 0,
      close: 100,
      pivot_count: 5,
      levels: [
        { price: 90, kind: 'support', touches: 3, last_touch_ms: 1 },
        { price: 110, kind: 'resistance', touches: 2, last_touch_ms: 2 },
      ],
    });
    render(<MarketData />);

    const chart = await screen.findByTestId('candle-chart');
    await waitFor(() => expect(chart).toHaveAttribute('data-levels', '2'));
    expect(getLevels).toHaveBeenCalledWith('BTCUSDT', '1m');
  });

  it('overlays anchored VWAP and its bands only while enabled', async () => {
    const user = userEvent.setup();
    getAnchoredVwap.mockResolvedValue({
      symbol: 'BTCUSDT',
      interval: '1m',
      from_ms: 0,
      to_ms: 60_000,
      anchor_ms: 0,
      bands: 2,
      points: [
        { open_time_ms: 0, vwap: 100, upper: [101, 102], lower: [99, 98], cumulative_volume: 1 },
        { open_time_ms: 60_000, vwap: 105, upper: [107, 109], lower: [103, 101], cumulative_volume: 3 },
      ],
    });
    render(<MarketData />);

    const chart = await screen.findByTestId('candle-chart');
    expect(chart).toHaveAttribute('data-overlays', '0');
    expect(getAnchoredVwap).not.toHaveBeenCalled();

    await user.click(screen.getByRole('checkbox', { name: 'Anchored VWAP' }));
    await waitFor(() => expect(chart).toHaveAttribute('data-overlays', '5'));
    expect(getAnchoredVwap).toHaveBeenCalledWith('BTCUSDT', '1m');

    await user.click(screen.getByRole('checkbox', { name: 'Anchored VWAP' }));
    expect(chart).toHaveAttribute('data-overlays', '0');
  });

  it('saves the current view, applies a saved workspace, and deletes it', async () => {
    const user = userEvent.setup();
    listChartWorkspaces.mockResolvedValue([
      {
        id: 'ws-1',
        tenant_id: 'tenant-1',
        name: 'Momentum view',
        symbol: 'BTCUSDT',
        interval: '1h',
        indicators: ['rsi'],
        created_at: '2026-12-15T00:00:00Z',
        updated_at: '2026-12-15T00:00:00Z',
      },
    ]);
    render(<MarketData />);
    await screen.findByText(/Indicators — BTCUSDT/);

    await user.type(screen.getByLabelText('Workspace name'), 'Scalp view');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(createChartWorkspace).toHaveBeenCalledWith({
        name: 'Scalp view',
        symbol: 'BTCUSDT',
        interval: '1m',
        indicators: expect.any(Array),
      }),
    );

    await user.selectOptions(screen.getByLabelText('Saved workspaces'), 'ws-1');
    await user.click(screen.getByRole('button', { name: 'Apply' }));
    expect(
      await screen.findByText(/Indicators — BTCUSDT \(1h\)/),
    ).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: 'RSI' })).toBeChecked();

    await user.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(deleteChartWorkspace).toHaveBeenCalledWith('ws-1'));
  });

  it('hides a series and its empty pane when toggled off', async () => {
    const user = userEvent.setup();
    getIndicators.mockResolvedValue({
      series: { rsi: [{ time_ms: 1, value: 55 }] },
    });
    render(<MarketData />);

    expect(await screen.findByText(/Momentum — BTCUSDT/)).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: 'RSI' }));

    expect(screen.queryByText(/Momentum — BTCUSDT/)).not.toBeInTheDocument();
  });

  it('shows the price-action panel and toggles its chart overlays', async () => {
    const user = userEvent.setup();
    getPriceAction.mockResolvedValue({
      symbol: 'BTCUSDT',
      interval: '1m',
      from_ms: 0,
      to_ms: 120_000,
      bars: 3,
      close: 100,
      structure: {
        trend: 'up',
        bias: 'bullish',
        swings: [
          { kind: 'low', price: 95, open_time_ms: 0, confirmed_at_ms: 0, label: 'HL' },
          { kind: 'high', price: 105, open_time_ms: 60_000, confirmed_at_ms: 60_000, label: 'HH' },
        ],
        events: [
          {
            kind: 'bos',
            direction: 'bullish',
            level: 105,
            swing_time_ms: 0,
            open_time_ms: 120_000,
            close: 106,
            confluence: [],
          },
        ],
      },
      patterns: [
        {
          name: 'double_top',
          family: 'reversal',
          direction: 'bearish',
          status: 'forming',
          points: [
            { open_time_ms: 0, price: 100 },
            { open_time_ms: 120_000, price: 95 },
          ],
          trigger: 95,
          invalidation: 100,
          target: 90,
          breakout_ms: null,
          touches: 2,
          confluence: [],
        },
      ],
      trendlines: [],
      mtf: {
        intervals: [],
        consensus: { score: 0, label: 'mixed', aligned: 0, total: 0 },
        conflicts: [],
      },
    });
    render(<MarketData />);

    const chart = await screen.findByTestId('candle-chart');
    await waitFor(() => expect(chart).toHaveAttribute('data-pa-swings', '2'));
    expect(chart).toHaveAttribute('data-pa-events', '1');
    expect(chart).toHaveAttribute('data-pa-patterns', '1');
    expect(getPriceAction).toHaveBeenCalledWith('BTCUSDT', '1m');

    await user.click(screen.getByLabelText('Pattern outlines'));

    await waitFor(() => expect(chart).toHaveAttribute('data-pa-patterns', '0'));
    expect(chart).toHaveAttribute('data-pa-swings', '2');
  });

  it('loads alert trigger markers only while the overlay is enabled', async () => {
    const user = userEvent.setup();
    render(<MarketData />);
    const chart = await screen.findByTestId('candle-chart');
    expect(listTriggerMarkers).not.toHaveBeenCalled();
    expect(chart).toHaveAttribute('data-alert-triggers', '0');

    await user.click(screen.getByLabelText('Alert triggers'));

    await waitFor(() => expect(listTriggerMarkers).toHaveBeenCalledWith('BTCUSDT', {}));
    await waitFor(() => expect(chart).toHaveAttribute('data-alert-triggers', '1'));

    await user.click(screen.getByLabelText('Alert triggers'));
    await waitFor(() => expect(chart).toHaveAttribute('data-alert-triggers', '0'));
  });
});
