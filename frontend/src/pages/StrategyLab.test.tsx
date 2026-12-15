import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Comparator, RuleCondition, Strategy } from '../types';
import StrategyLab from './StrategyLab';

const {
  listSymbols,
  listStrategies,
  createStrategy,
  runStrategyBacktest,
  deleteStrategy,
  createPaperPortfolio,
  listPaperPortfolios,
  getPaperPortfolio,
  stopPaperPortfolio,
} = vi.hoisted(() => ({
  listSymbols: vi.fn(),
  listStrategies: vi.fn(),
  createStrategy: vi.fn(),
  runStrategyBacktest: vi.fn(),
  deleteStrategy: vi.fn(),
  createPaperPortfolio: vi.fn(),
  listPaperPortfolios: vi.fn(),
  getPaperPortfolio: vi.fn(),
  stopPaperPortfolio: vi.fn(),
}));

vi.mock('../api/client', () => ({
  client: {
    listSymbols,
    listStrategies,
    createStrategy,
    runStrategyBacktest,
    deleteStrategy,
    createPaperPortfolio,
    listPaperPortfolios,
    getPaperPortfolio,
    stopPaperPortfolio,
  },
}));

const condition = (comparator: Comparator, threshold: number): RuleCondition => ({
  type: 'condition',
  symbol: 'BTCUSDT',
  comparator,
  threshold,
});

const saved: Strategy = {
  id: 'strategy-1',
  name: 'Breakout',
  symbol: 'BTCUSDT',
  interval: '1m',
  entry_expression: condition('above', 100),
  exit_expression: condition('below', 90),
  position_size: 0.5,
  enabled: true,
  created_at: '2026-12-14T00:00:00Z',
};

const backtest = {
  symbol: 'BTCUSDT',
  interval: '1m',
  bars: 100,
  final_equity: 10420.5,
  total_return_pct: 4.2,
  win_rate_pct: 60,
  max_drawdown_pct: 3.1,
  exposure_pct: 40,
  fills: [],
  trades: [
    { entry_time_ms: 1, entry_price: 100, exit_time_ms: 2, exit_price: 104, pnl_pct: 4 },
  ],
  equity_curve: [
    { open_time_ms: 1, equity: 10000 },
    { open_time_ms: 2, equity: 10200 },
    { open_time_ms: 3, equity: 10420.5 },
  ],
};

const portfolio = {
  id: 'paper-1',
  tenant_id: 'tenant-1',
  strategy_id: 'strategy-1',
  symbol: 'BTCUSDT',
  interval: '1m',
  initial_equity: 10000,
  cash: 5000,
  position_size: 0.5,
  status: 'active',
  mark_price: 105,
  equity: 10250,
  unrealized_pnl: 250,
  realized_pnl: 0,
  open_position: null,
  fills: [],
};

beforeEach(() => {
  listSymbols.mockReset().mockResolvedValue({ symbols: ['BTCUSDT', 'ETHUSDT'] });
  listStrategies.mockReset().mockResolvedValue([saved]);
  createStrategy.mockReset().mockResolvedValue({ id: 'strategy-2' });
  runStrategyBacktest.mockReset().mockResolvedValue(backtest);
  deleteStrategy.mockReset().mockResolvedValue(undefined);
  createPaperPortfolio.mockReset().mockResolvedValue({ id: 'paper-2' });
  listPaperPortfolios.mockReset().mockResolvedValue([portfolio]);
  getPaperPortfolio.mockReset().mockResolvedValue({
    ...portfolio,
    fills: [
      { side: 'buy', price: 100, size: 1, notional: 100, reason: 'entry', fill_time_ms: 10 },
    ],
  });
  stopPaperPortfolio.mockReset().mockResolvedValue({ ...portfolio, status: 'stopped' });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('StrategyLab page', () => {
  it('lists saved strategies', async () => {
    render(<StrategyLab />);
    expect(await screen.findByText('Breakout')).toBeInTheDocument();
    expect(screen.getByText(/BTCUSDT · 1m · position 50%/)).toBeInTheDocument();
  });

  it('saves a strategy built from the form', async () => {
    const user = userEvent.setup();
    render(<StrategyLab />);
    await screen.findByText('Breakout');

    await user.type(screen.getByPlaceholderText('Breakout'), 'My strategy');
    await user.click(screen.getByRole('button', { name: 'Save strategy' }));

    expect(createStrategy).toHaveBeenCalledTimes(1);
    const input = createStrategy.mock.calls[0][0];
    expect(input.name).toBe('My strategy');
    expect(input.symbol).toBe('BTCUSDT');
    expect(input.entry_expression).toEqual({
      type: 'condition',
      symbol: 'BTCUSDT',
      comparator: 'above',
      threshold: 0,
    });
    expect(input.exit_expression.comparator).toBe('below');
  });

  it('shows paper portfolios and can start one from a strategy', async () => {
    const user = userEvent.setup();
    render(<StrategyLab />);
    await screen.findByText('Breakout');

    expect(await screen.findByText('10250.00')).toBeInTheDocument();
    expect(screen.getByText('2.50%')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Paper trade' }));

    expect(createPaperPortfolio).toHaveBeenCalledWith('strategy-1');
    expect(listPaperPortfolios).toHaveBeenCalledTimes(2);
  });

  it('loads fills on demand and stops a portfolio', async () => {
    const user = userEvent.setup();
    render(<StrategyLab />);
    await screen.findByText('Breakout');

    await user.click(screen.getByRole('button', { name: 'Details' }));
    expect(getPaperPortfolio).toHaveBeenCalledWith('paper-1');
    expect(await screen.findByText('buy entry')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Stop' }));
    expect(stopPaperPortfolio).toHaveBeenCalledWith('paper-1');
  });

  it('runs a backtest and shows its metrics', async () => {
    const user = userEvent.setup();
    render(<StrategyLab />);
    await screen.findByText('Breakout');

    await user.click(screen.getByRole('button', { name: 'Run backtest' }));

    expect(runStrategyBacktest).toHaveBeenCalledWith({
      symbol: 'BTCUSDT',
      interval: '1m',
      days: 7,
      entry_expression: saved.entry_expression,
      exit_expression: saved.exit_expression,
      position_size: 0.5,
    });
    expect(await screen.findByText('4.20%')).toBeInTheDocument();
    expect(screen.getByText('10420.50')).toBeInTheDocument();
    expect(screen.getByText('60.0%')).toBeInTheDocument();
    expect(screen.getByLabelText('Equity curve')).toBeInTheDocument();
  });

  it('deletes a strategy', async () => {
    const user = userEvent.setup();
    render(<StrategyLab />);
    await screen.findByText('Breakout');

    await user.click(screen.getByRole('button', { name: 'Delete' }));

    expect(deleteStrategy).toHaveBeenCalledWith('strategy-1');
    expect(listStrategies).toHaveBeenCalledTimes(2);
  });

  it('reports a failed backtest', async () => {
    const user = userEvent.setup();
    runStrategyBacktest.mockRejectedValue(new Error('no candles'));
    render(<StrategyLab />);
    await screen.findByText('Breakout');

    await user.click(screen.getByRole('button', { name: 'Run backtest' }));
    expect(await screen.findByText('no candles')).toBeInTheDocument();
  });
});
