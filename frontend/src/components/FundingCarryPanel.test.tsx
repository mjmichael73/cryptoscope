import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import FundingCarryPanel from './FundingCarryPanel';

const { getFundingCarry } = vi.hoisted(() => ({ getFundingCarry: vi.fn() }));
vi.mock('../api/client', () => ({ client: { getFundingCarry } }));

describe('FundingCarryPanel', () => {
  beforeEach(() => { getFundingCarry.mockReset(); });

  it('projects carry from stored samples', async () => {
    getFundingCarry.mockResolvedValue({
      symbol: 'BTCUSDT', position: 'short_perp', hours: 24, periods: 3, notional: 10_000,
      samples_used: 3, mean_rate: 0.0002, latest_rate: 0.0003,
      annualized_funding_pct: 21.9, projected_carry: 6, break_even_move_pct: 0.06,
      consistency_pct: 100,
    });
    render(<FundingCarryPanel />);
    await userEvent.click(screen.getByRole('button', { name: 'Project carry' }));
    expect(await screen.findByText('+6.00')).toBeInTheDocument();
    expect(getFundingCarry).toHaveBeenCalledWith('BTCUSDT', 24, 10000, 'short_perp');
    expect(screen.getByText('+0.06%')).toBeInTheDocument();
    expect(screen.getByText(/3 samples/)).toBeInTheDocument();
  });

  it('surfaces projection errors', async () => {
    getFundingCarry.mockRejectedValue(new Error('no funding samples available'));
    render(<FundingCarryPanel />);
    await userEvent.click(screen.getByRole('button', { name: 'Project carry' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('no funding samples available');
  });
});
