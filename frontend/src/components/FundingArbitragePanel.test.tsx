import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import FundingArbitragePanel from './FundingArbitragePanel';

const { getFundingArbitrage, getFundingCarry } = vi.hoisted(() => ({
  getFundingArbitrage: vi.fn(),
  getFundingCarry: vi.fn(),
}));
vi.mock('../api/client', () => ({ client: { getFundingArbitrage, getFundingCarry } }));

const sample = (overrides: Partial<Record<string, unknown>> = {}) => ({
  symbol: 'BTCUSDT',
  ts_ms: 1_700_000_000_000,
  funding_rate: 0.0001,
  annualized_funding_pct: 10.95,
  mark_price: 42_000,
  open_interest: 12_345,
  long_short_ratio: 1.75,
  source: 'binance',
  ...overrides,
});

beforeEach(() => {
  getFundingArbitrage.mockReset().mockResolvedValue([]);
  getFundingCarry.mockReset().mockResolvedValue({
    symbol: 'BTCUSDT', position: 'short_perp', hours: 24, periods: 3, notional: 10_000,
    samples_used: 2, mean_rate: 0.0002, latest_rate: 0.0003,
    annualized_funding_pct: 21.9, projected_carry: 6, break_even_move_pct: 0.06,
    consistency_pct: 100,
  });
});

describe('FundingArbitragePanel', () => {
  it('renders ranked rows with annualized funding and context', async () => {
    getFundingArbitrage.mockResolvedValue([
      sample({
        symbol: 'ETHUSDT',
        funding_rate: -0.0004,
        annualized_funding_pct: -43.8,
        mark_price: 2_200,
        open_interest: 900,
        long_short_ratio: 0.8,
      }),
      sample(),
    ]);

    render(<FundingArbitragePanel />);

    expect(await screen.findByText('ETHUSDT')).toBeInTheDocument();
    expect(screen.getByText('-43.80%')).toBeInTheDocument();
    expect(screen.getByText('12,345')).toBeInTheDocument();
    // The API's ranking is the display order, not re-sorted in the panel.
    const rows = screen.getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('ETHUSDT');
    expect(rows[1]).toHaveTextContent('BTCUSDT');
  });

  it('shows an empty state when no samples exist', async () => {
    render(<FundingArbitragePanel />);

    expect(
      await screen.findByText(/No derivatives samples/i),
    ).toBeInTheDocument();
  });

  it('shows the error when the read fails', async () => {
    getFundingArbitrage.mockRejectedValue(new Error('boom'));

    render(<FundingArbitragePanel />);

    expect(await screen.findByRole('alert')).toHaveTextContent('boom');
  });
});
