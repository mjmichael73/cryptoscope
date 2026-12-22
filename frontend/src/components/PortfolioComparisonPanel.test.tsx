import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { PaperAnalytics, PaperPortfolio } from '../types';
import PortfolioComparisonPanel from './PortfolioComparisonPanel';

const { comparePaperPortfolios } = vi.hoisted(() => ({
  comparePaperPortfolios: vi.fn(),
}));
vi.mock('../api/client', () => ({ client: { comparePaperPortfolios } }));

const portfolio = (
  id: string,
  overrides: Partial<PaperPortfolio> = {},
): PaperPortfolio => ({
  id,
  tenant_id: 'tenant-1',
  strategy_id: `strategy-${id}`,
  symbol: 'BTCUSDT',
  interval: '1m',
  initial_equity: 10_000,
  cash: 10_000,
  position_size: 0,
  status: 'active',
  mark_price: 100,
  equity: 10_000,
  unrealized_pnl: 0,
  realized_pnl: 0,
  open_position: null,
  fills: [],
  ...overrides,
});

const analytics = (
  portfolioId: string,
  returnPct: number,
  overrides: Partial<PaperAnalytics> = {},
): PaperAnalytics => ({
  portfolio_id: portfolioId,
  initial_equity: 10_000,
  equity: 10_000 + returnPct * 100,
  realized_pnl: returnPct * 100,
  unrealized_pnl: 0,
  total_return_pct: returnPct,
  closed_trades: 3,
  wins: 2,
  losses: 1,
  win_rate_pct: 66.7,
  avg_win: 120,
  avg_loss: -40,
  profit_factor: 2.0,
  expectancy: 66.7,
  average_r: 0.25,
  max_drawdown_pct: 4.2,
  sharpe: 1.1,
  equity_curve: [],
  ...overrides,
});

beforeEach(() => {
  comparePaperPortfolios.mockReset().mockResolvedValue([]);
});

describe('PortfolioComparisonPanel', () => {
  it('compares the selected portfolios and shows the API ranking', async () => {
    comparePaperPortfolios.mockResolvedValue([
      analytics('paper-2', 5.0),
      analytics('paper-1', 1.0),
    ]);
    render(
      <PortfolioComparisonPanel
        portfolios={[
          portfolio('paper-1', { symbol: 'BTCUSDT' }),
          portfolio('paper-2', { symbol: 'ETHUSDT' }),
        ]}
      />,
    );

    fireEvent.click(screen.getByLabelText('ETHUSDT 1m'));
    fireEvent.click(screen.getByLabelText('BTCUSDT 1m'));
    fireEvent.click(screen.getByRole('button', { name: /compare/i }));

    expect(await screen.findByRole('table')).toBeInTheDocument();
    expect(comparePaperPortfolios).toHaveBeenCalledWith(['paper-1', 'paper-2']);
    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('ETHUSDT');
    expect(rows[0]).toHaveTextContent('+5.00%');
    expect(rows[1]).toHaveTextContent('BTCUSDT');
  });

  it('needs at least two selections to compare', () => {
    render(<PortfolioComparisonPanel portfolios={[portfolio('paper-1')]} />);

    expect(screen.getByRole('button', { name: /compare/i })).toBeDisabled();
  });

  it('shows the error when the comparison fails', async () => {
    comparePaperPortfolios.mockRejectedValue(new Error('boom'));
    render(
      <PortfolioComparisonPanel
        portfolios={[
          portfolio('paper-1', { symbol: 'BTCUSDT' }),
          portfolio('paper-2', { symbol: 'ETHUSDT' }),
        ]}
      />,
    );

    fireEvent.click(screen.getByLabelText('BTCUSDT 1m'));
    fireEvent.click(screen.getByLabelText('ETHUSDT 1m'));
    fireEvent.click(screen.getByRole('button', { name: /compare/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent('boom');
  });
});
