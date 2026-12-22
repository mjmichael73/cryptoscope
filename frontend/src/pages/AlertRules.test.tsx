import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { BacktestRun } from '../types';
import AlertRules from './AlertRules';

const {
  listAlertRules, listSymbols, listAlertTemplates, createAlertRule, deleteAlertRule,
  createBacktestRun, getBacktestRun, getCandles,
  cancelBacktestRun, retryBacktestRun,
  listNotificationChannels, getRuleChannels, setRuleChannels,
  createOptimizationRun, getOptimizationRun, listPaperPortfolios,
  previewAlertRule,
} = vi.hoisted(() => ({
  listAlertRules: vi.fn(), listSymbols: vi.fn(), listAlertTemplates: vi.fn(),
  createAlertRule: vi.fn(), deleteAlertRule: vi.fn(),
  createBacktestRun: vi.fn(), getBacktestRun: vi.fn(), getCandles: vi.fn(),
  cancelBacktestRun: vi.fn(), retryBacktestRun: vi.fn(),
  listNotificationChannels: vi.fn(), getRuleChannels: vi.fn(), setRuleChannels: vi.fn(),
  createOptimizationRun: vi.fn(), getOptimizationRun: vi.fn(), listPaperPortfolios: vi.fn(),
  previewAlertRule: vi.fn(),
}));
vi.mock('../api/client', () => ({
  client: {
    listAlertRules, listSymbols, listAlertTemplates, createAlertRule, deleteAlertRule,
    createBacktestRun, getBacktestRun, getCandles,
    cancelBacktestRun, retryBacktestRun,
    listNotificationChannels, getRuleChannels, setRuleChannels,
    createOptimizationRun, getOptimizationRun, listPaperPortfolios,
    previewAlertRule,
  },
}));

// The real chart needs layout measurements, so record the props it receives.
vi.mock('../components/CandleChart', () => ({
  default: ({
    candles,
    markers,
  }: {
    candles: unknown[];
    markers?: unknown[];
  }) => (
    <div
      data-testid="candle-chart"
      data-candles={candles.length}
      data-markers={markers?.length ?? 0}
    />
  ),
}));

const rule = {
  id: 'rule-1', tenant_id: 'tenant-1', symbol: 'BTCUSDT', comparator: 'above' as const,
  threshold: 65000, status: 'active', created_at: '2026-11-14T12:00:00Z', updated_at: '2026-11-14T12:00:00Z',
  interval: '5m', window_seconds: null, cooldown_seconds: 300,
};

beforeEach(() => {
  listAlertRules.mockReset().mockResolvedValue([rule]);
  listSymbols.mockReset().mockResolvedValue({ symbols: ['BTCUSDT'] });
  listAlertTemplates.mockReset().mockResolvedValue([]);
  createAlertRule.mockReset().mockResolvedValue({ id: 'rule-2' });
  listNotificationChannels.mockReset().mockResolvedValue([]);
  getRuleChannels.mockReset().mockResolvedValue({ rule_id: 'rule-1', channel_ids: [] });
  setRuleChannels.mockReset().mockResolvedValue({ rule_id: 'rule-1', channel_ids: [] });
  deleteAlertRule.mockReset().mockResolvedValue(undefined);
  createBacktestRun.mockReset();
  getBacktestRun.mockReset();
  getCandles.mockReset().mockResolvedValue({ candles: [] });
  cancelBacktestRun.mockReset();
  retryBacktestRun.mockReset();
  createOptimizationRun.mockReset();
  getOptimizationRun.mockReset();
  listPaperPortfolios.mockReset().mockResolvedValue([
    {
      id: 'paper-1', tenant_id: 'tenant-1', strategy_id: 'strategy-1', symbol: 'BTCUSDT',
      interval: '1m', initial_equity: 10000, cash: 10000, position_size: 1,
      status: 'active', mark_price: null, equity: 10000, unrealized_pnl: 0,
      realized_pnl: 0, open_position: null, fills: [],
    },
  ]);
  vi.stubGlobal('confirm', vi.fn().mockReturnValue(true));
  previewAlertRule.mockReset();
});

const backtestRun: BacktestRun = {
  id: 'run-1', tenant_id: 'tenant-1', rule_id: 'rule-1', symbol: 'BTCUSDT', symbol_b: null,
  interval: '5m', comparator: 'above', threshold: 65000, window_seconds: null,
  cooldown_seconds: 300, from_ms: 1_700_000_000_000, to_ms: 1_700_604_800_000,
  status: 'succeeded', bars: 1200, trigger_count: 4,
  result: {
    bars: 1200, trigger_count: 4,
    triggers: [{ open_time_ms: 1_700_600_000_000, close: 66000, value: 66000 }],
    triggers_truncated: false, warmup_bars: 2, window_fits_history: true,
    forward_returns: {
      '1h': { mean_pct: 1.2, win_rate_pct: 75, samples: 4 },
      '4h': { mean_pct: null, win_rate_pct: null, samples: 0 },
      '1d': { mean_pct: null, win_rate_pct: null, samples: 0 },
    },
    max_adverse_excursion_pct: -2.5, longest_quiet_seconds: 7200,
    evaluation: 'close_based', note: 'Evaluated on candle closes only.',
    symbol_b: null, aligned_bars: null,
  },
  error: null, created_at: '2026-11-28T00:00:00Z',
  started_at: '2026-11-28T00:00:00Z', finished_at: '2026-11-28T00:00:01Z',
};

describe('AlertRules page', () => {
  it('previews an unsaved flat rule without creating it', async () => {
    previewAlertRule.mockResolvedValue({
      symbol: 'BTCUSDT',
      comparator: 'above',
      interval: '1m',
      bars: 3,
      trigger_count: 1,
      triggers: [
        { open_time_ms: 1_710_000_060_000, close: 51_000, value: 51_000 },
      ],
      warmup_bars: 2,
      window_fits_history: true,
      evaluation: 'close_based',
      note: 'Evaluated on candle closes only.',
    });
    render(<AlertRules />);

    await userEvent.type(screen.getByPlaceholderText('10000.0'), '50000');
    await userEvent.click(screen.getByRole('button', { name: 'Preview' }));

    expect(await screen.findByText(/1 trigger/)).toBeInTheDocument();
    expect(screen.getByText(/3 bars/)).toBeInTheDocument();
    expect(previewAlertRule).toHaveBeenCalledWith(
      expect.objectContaining({
        symbol: 'BTCUSDT',
        comparator: 'above',
        threshold: 50000,
        interval: '1m',
      }),
    );
    expect(createAlertRule).not.toHaveBeenCalled();
  });

  it('shows a preview error without creating the rule', async () => {
    previewAlertRule.mockRejectedValue(new Error('window_seconds required'));
    render(<AlertRules />);

    await userEvent.type(screen.getByPlaceholderText('10000.0'), '50000');
    await userEvent.click(screen.getByRole('button', { name: 'Preview' }));

    expect(await screen.findByText('window_seconds required')).toBeInTheDocument();
    expect(createAlertRule).not.toHaveBeenCalled();
  });
  it('renders fetched rules in the rules table', async () => {
    render(<AlertRules />);
    expect(await screen.findByRole('table', { name: 'Alert rules' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Symbol' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'BTCUSDT' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'Above' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: '65000' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: '5m' })).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'active' })).toBeInTheDocument();
  });

  it('deletes after confirmation and reloads rules', async () => {
    const user = userEvent.setup();
    render(<AlertRules />);
    await screen.findByRole('table', { name: 'Alert rules' });
    await user.click(screen.getByRole('button', { name: 'Delete rule for BTCUSDT' }));
    expect(window.confirm).toHaveBeenCalled();
    await waitFor(() => expect(deleteAlertRule).toHaveBeenCalledWith('rule-1'));
    await waitFor(() => expect(listAlertRules).toHaveBeenCalledTimes(2));
  });

  it('shows the empty state when there are no rules', async () => {
    listAlertRules.mockResolvedValue([]);
    render(<AlertRules />);
    expect(await screen.findByText('No alert rules configured.')).toBeInTheDocument();
  });

  it('creates a cross-venue spread rule with both symbols', async () => {
    const user = userEvent.setup();
    listSymbols.mockResolvedValue({ symbols: ['BTCUSDT', 'BTCUSD'] });
    render(<AlertRules />);
    await screen.findByRole('table', { name: 'Alert rules' });

    await user.selectOptions(screen.getByRole('combobox', { name: 'Comparator' }), 'spread_above');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Quote symbol' }), 'BTCUSD');
    await user.type(screen.getByPlaceholderText('10000.0'), '25');
    await user.click(screen.getByRole('button', { name: 'Create Rule' }));

    await waitFor(() =>
      expect(createAlertRule).toHaveBeenCalledWith(
        expect.objectContaining({
          symbol: 'BTCUSDT',
          symbol_b: 'BTCUSD',
          comparator: 'spread_above',
          threshold: 25,
        }),
      ),
    );
  });

  it('attaches a paper action to a new rule', async () => {
    const user = userEvent.setup();
    render(<AlertRules />);
    await screen.findByRole('table', { name: 'Alert rules' });

    await user.selectOptions(screen.getByRole('combobox', { name: 'Paper action' }), 'buy');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Paper portfolio' }), 'paper-1');
    await user.type(screen.getByPlaceholderText('10000.0'), '65000');
    await user.click(screen.getByRole('button', { name: 'Create Rule' }));

    await waitFor(() =>
      expect(createAlertRule).toHaveBeenCalledWith(
        expect.objectContaining({
          paper_action: 'buy',
          paper_portfolio_id: 'paper-1',
        }),
      ),
    );
  });

  it('queues a backtest and renders its metrics', async () => {
    const user = userEvent.setup();
    createBacktestRun.mockResolvedValue(backtestRun);
    render(<AlertRules />);
    await screen.findByRole('table', { name: 'Alert rules' });

    await user.click(screen.getByRole('button', { name: 'Backtest rule for BTCUSDT' }));

    await waitFor(() => expect(createBacktestRun).toHaveBeenCalledWith('rule-1', 7));
    expect(await screen.findByText('Bars evaluated')).toBeInTheDocument();
    expect(screen.getByText('+1.20%')).toBeInTheDocument();
    expect(screen.getByText(/Evaluated on candle closes only/)).toBeInTheDocument();
  });

  it('plots the run triggers on the candles of the chart window', async () => {
    const user = userEvent.setup();
    createBacktestRun.mockResolvedValue(backtestRun);
    getCandles.mockResolvedValue({
      candles: [
        { open_time_ms: 1_700_599_700_000, open: 65000, high: 66000, low: 64900, close: 65500, volume: 1 },
        { open_time_ms: 1_700_600_000_000, open: 65500, high: 66500, low: 65400, close: 66000, volume: 2 },
      ],
    });
    render(<AlertRules />);
    await screen.findByRole('table', { name: 'Alert rules' });

    await user.click(screen.getByRole('button', { name: 'Backtest rule for BTCUSDT' }));

    const chart = await screen.findByTestId('candle-chart');
    expect(getCandles).toHaveBeenCalledWith(
      'BTCUSDT',
      '5m',
      backtestRun.to_ms - 300 * 300_000,
      backtestRun.to_ms,
    );
    expect(chart).toHaveAttribute('data-candles', '2');
    expect(chart).toHaveAttribute('data-markers', '1');
    expect(screen.getByText(/1 of 4 in view/)).toBeInTheDocument();
  });

  it('cancels a queued run and shows it stopped', async () => {
    const user = userEvent.setup();
    const pendingRun: BacktestRun = {
      ...backtestRun, status: 'pending', bars: 0, trigger_count: 0, result: null,
      started_at: null, finished_at: null,
    };
    createBacktestRun.mockResolvedValue(pendingRun);
    getBacktestRun.mockResolvedValue(pendingRun);
    cancelBacktestRun.mockResolvedValue({
      ...pendingRun, status: 'cancelled', error: 'cancelled by tenant',
    });
    render(<AlertRules />);
    await screen.findByRole('table', { name: 'Alert rules' });

    await user.click(screen.getByRole('button', { name: 'Backtest rule for BTCUSDT' }));
    await user.click(await screen.findByRole('button', { name: 'Cancel backtest run' }));

    await waitFor(() => expect(cancelBacktestRun).toHaveBeenCalledWith('run-1'));
    expect(await screen.findByText('Backtest cancelled before it finished.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cancel backtest run' })).not.toBeInTheDocument();
  });

  it('retries a failed run in place', async () => {
    const user = userEvent.setup();
    const failedRun: BacktestRun = {
      ...backtestRun, status: 'failed', bars: 0, trigger_count: 0, result: null,
      error: 'query service unavailable', finished_at: '2026-11-28T00:00:01Z',
    };
    createBacktestRun.mockResolvedValue(failedRun);
    getBacktestRun.mockResolvedValue({ ...failedRun, status: 'pending', error: null });
    retryBacktestRun.mockResolvedValue({
      ...failedRun, status: 'pending', error: null, finished_at: null,
    });
    render(<AlertRules />);
    await screen.findByRole('table', { name: 'Alert rules' });

    await user.click(screen.getByRole('button', { name: 'Backtest rule for BTCUSDT' }));
    expect(await screen.findByText('query service unavailable')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Retry backtest run' }));

    await waitFor(() => expect(retryBacktestRun).toHaveBeenCalledWith('run-1'));
    expect(await screen.findByText('Replaying candles…')).toBeInTheDocument();
  });

  it('opens the optimizer seeded with the rule parameters', async () => {
    const user = userEvent.setup();
    render(<AlertRules />);
    await screen.findByRole('table', { name: 'Alert rules' });

    await user.click(screen.getByRole('button', { name: 'Optimize rule for BTCUSDT' }));

    expect(
      screen.getByRole('region', { name: 'Optimize rule for BTCUSDT' }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('Threshold sweep')).toHaveValue('65000');
  });
});
