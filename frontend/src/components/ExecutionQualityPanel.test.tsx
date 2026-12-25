import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import ExecutionQualityPanel from './ExecutionQualityPanel';

const getExecutionQuality = vi.hoisted(() => vi.fn());
vi.mock('../api/client', () => ({ client: { getExecutionQuality } }));

describe('ExecutionQualityPanel', () => {
  it('loads and renders execution quality', async () => {
    getExecutionQuality.mockResolvedValue({
      portfolio_id: 'p1',
      fills: 2,
      buy_fills: 1,
      sell_fills: 1,
      total_notional: 200,
      total_fees: 2,
      avg_fee_bps: 100,
      avg_slippage_bps: 5,
      worst_slippage_bps: 10,
      total_cost_drag: 3,
      cost_drag_bps: 150,
      grade: 'poor',
    });
    const user = userEvent.setup();
    render(<ExecutionQualityPanel portfolioId="p1" />);
    await user.click(screen.getByRole('button', { name: 'Load quality' }));
    expect(await screen.findByText('poor')).toBeInTheDocument();
    expect(getExecutionQuality).toHaveBeenCalledWith('p1');
  });
});
