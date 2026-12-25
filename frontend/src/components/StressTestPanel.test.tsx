import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import StressTestPanel from './StressTestPanel';

const stressPortfolio = vi.hoisted(() => vi.fn());

vi.mock('../api/client', () => ({ client: { stressPortfolio } }));

const positions = [
  { symbol: 'BTCUSDT', side: 'long' as const, quantity: 2, price: 100 },
  { symbol: 'ETHUSDT', side: 'short' as const, quantity: 3, price: 50 },
];

const report = {
  as_of_ms: 1_700_000_000_000,
  benchmark: 'BTCUSDT',
  benchmark_shock_pct: -20,
  positions: [
    {
      symbol: 'BTCUSDT',
      side: 'long',
      quantity: 2,
      base_price: 100,
      shocked_price: 80,
      base_value: 200,
      shocked_value: 160,
      pnl: -40,
      base_weight_pct: 57.14,
      shocked_weight_pct: 57.14,
    },
    {
      symbol: 'ETHUSDT',
      side: 'short',
      quantity: 3,
      base_price: 50,
      shocked_price: 40,
      base_value: -150,
      shocked_value: -120,
      pnl: 30,
      base_weight_pct: 42.86,
      shocked_weight_pct: 42.86,
    },
  ],
  base_market_value: 50,
  stressed_market_value: 40,
  pnl: -10,
  pnl_pct: -20,
  missing_symbols: [],
};

beforeEach(() => {
  stressPortfolio.mockReset().mockResolvedValue(report);
});

describe('StressTestPanel', () => {
  it('runs a benchmark shock and renders the impact table', async () => {
    const user = userEvent.setup();
    render(<StressTestPanel positions={positions} />);

    const input = screen.getByRole('spinbutton', { name: 'Market shock (%)' });
    await user.clear(input);
    await user.type(input, '-30');
    await user.click(screen.getByRole('button', { name: 'Run stress test' }));

    await waitFor(() =>
      expect(stressPortfolio).toHaveBeenCalledWith(
        [
          { symbol: 'BTCUSDT', side: 'long', quantity: 2, average_cost: 100 },
          { symbol: 'ETHUSDT', side: 'short', quantity: 3, average_cost: 50 },
        ],
        { benchmark: 'BTCUSDT', benchmark_shock_pct: -30 },
      ),
    );

    const table = await screen.findByRole('table', { name: 'Stress impact' });
    expect(within(table).getByText('BTCUSDT')).toBeInTheDocument();
    expect(within(table).getByText('-40.00')).toBeInTheDocument();
    expect(screen.getByText('-10.00 (-20.00%)')).toBeInTheDocument();
  });

  it('disables the action without positions', () => {
    render(<StressTestPanel positions={[]} />);
    expect(screen.getByRole('button', { name: 'Run stress test' })).toBeDisabled();
  });

  it('shows API errors', async () => {
    stressPortfolio.mockRejectedValue(new Error('shock out of range'));
    const user = userEvent.setup();
    render(<StressTestPanel positions={positions} />);

    await user.click(screen.getByRole('button', { name: 'Run stress test' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('shock out of range');
  });
});
